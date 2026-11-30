"""
Measure how /query and /health behave under concurrent slow generation.

It starts the real API (uvicorn, in this process) on a free local port, with a
STAND-IN generator that just sleeps (no Ollama is used), and fires concurrent
queries while probing /health. Nothing touches your real database: every path
is a temporary folder.

    PowerShell:   cd src\\backend
                  python tools\\measure_concurrency.py
                  python tools\\measure_concurrency.py --users 10 --per-user 5 --delay 3

It prints one table per scenario. Run it before and after a change to compare.
The generator is a sleep, so latencies show the API's behaviour, not model speed.
"""

import argparse
import logging
import os
import socket
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "tests"))


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def percentile(values, pct):
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(pct / 100 * (len(ordered) - 1))))]


def rss_mb():
    try:
        import psutil  # optional

        return psutil.Process().memory_info().rss / 1048576
    except ImportError:
        pass
    try:
        with open("/proc/self/status") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024
    except OSError:
        pass
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--users", type=int, default=10, help="distinct signed-in users (scenario 1)")
    parser.add_argument("--per-user", type=int, default=5, help="concurrent queries per user (scenario 1)")
    parser.add_argument("--flood", type=int, default=50, help="queries from ONE user (scenario 2)")
    parser.add_argument("--delay", type=float, default=3.0, help="seconds the stand-in generator takes")
    args = parser.parse_args()

    workdir = tempfile.mkdtemp(prefix="measure_")
    os.environ.update(
        RAG_SKIP_DOTENV="1", KNOWLEDGE_DB_PATH=f"{workdir}/k.db", RETRIEVAL_INDEX_DIR=f"{workdir}/idx",
        AUTH_SECRET_FILE=f"{workdir}/secret.key", AUDIT_LOG_FILE=f"{workdir}/audit.log", AUDIT_LOG_CONSOLE="0",
    )
    logging.disable(logging.CRITICAL)

    import httpx
    import uvicorn

    import database
    from auth_helpers import make_account, open_session
    from fake_embedder import BagOfWordsEmbedder
    from llm import config as llm_config
    from llm import runtime as llm_runtime
    from llm.service import Answer
    from retrieval import builder, runtime as retrieval_runtime
    from retrieval_helpers import seed_document

    import main

    database.init_db()
    seed_document("course_materials", "fees.txt", text="Tuition fees must be paid before the semester registration deadline each year")
    retrieval_runtime.set_embedder_override(BagOfWordsEmbedder())
    builder.build_indexes(retrieval_runtime.get_embedder())

    state = {"active": 0, "peak": 0}
    lock = threading.Lock()

    class SlowGenerator:
        def generate(self, question, hits):
            with lock:
                state["active"] += 1
                state["peak"] = max(state["peak"], state["active"])
            try:
                time.sleep(args.delay)
            finally:
                with lock:
                    state["active"] -= 1
            return Answer("Fees are due before the deadline [1].", True, hits[:1], hits, "stand-in")

    llm_runtime.set_generator_override(SlowGenerator())

    port = free_port()

    class Server(uvicorn.Server):
        def install_signal_handlers(self):
            pass

    server = Server(uvicorn.Config(main.app, host="127.0.0.1", port=port, log_level="critical"))
    threading.Thread(target=server.run, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            httpx.get(base + "/health", timeout=1)
            break
        except httpx.HTTPError:
            time.sleep(0.1)

    payload = {"question": "when must I pay the tuition fee", "purpose": "academic", "knowledge_scope": ["course_materials"]}
    limits = httpx.Limits(max_connections=400, max_keepalive_connections=0)

    def make_users(count):
        users = []
        for _ in range(count):
            cookies, headers = open_session(make_account("student"))
            users.append((cookies, headers))
        return users

    def scenario(title, plan):
        """plan: list of (cookies, headers), one entry per request to fire at the same moment."""
        state.update(active=0, peak=0)
        results, health, stop = [], [], threading.Event()
        threads_before, rss_before = threading.active_count(), rss_mb()
        peak_threads = [threads_before]

        def fire(cookies, headers):
            started = time.perf_counter()
            try:
                with httpx.Client(timeout=120, limits=limits) as http:
                    response = http.post(base + "/query", json=payload, cookies=cookies, headers=headers)
                code = response.json().get("error_code") or response.json().get("status")
                results.append((response.status_code, code, time.perf_counter() - started))
            except httpx.HTTPError as error:
                results.append((0, type(error).__name__, time.perf_counter() - started))

        def probe():
            with httpx.Client(timeout=120) as http:
                while not stop.is_set():
                    started = time.perf_counter()
                    try:
                        ok = http.get(base + "/health").status_code == 200
                    except httpx.HTTPError:
                        ok = False
                    health.append((ok, time.perf_counter() - started))
                    peak_threads[0] = max(peak_threads[0], threading.active_count())
                    time.sleep(0.1)

        prober = threading.Thread(target=probe, daemon=True)
        prober.start()
        time.sleep(0.3)  # a few idle /health samples first
        wall = time.perf_counter()
        workers = [threading.Thread(target=fire, args=item) for item in plan]
        [worker.start() for worker in workers]
        [worker.join() for worker in workers]
        wall = time.perf_counter() - wall
        stop.set()
        prober.join()

        by_status = {}
        for status, code, _ in results:
            by_status.setdefault(f"{status} {code}", []).append(_)
        print(f"\n=== {title} ===")
        print(f"requests fired together : {len(plan)}   generator delay: {args.delay}s   wall time: {wall:.1f}s")
        print(f"peak generations running at once (stand-in generator): {state['peak']}")
        print("outcomes:")
        for key, values in sorted(by_status.items()):
            print(f"  {key:<34} x{len(values):<3} latency p50 {percentile(values, 50):6.2f}s  max {max(values):6.2f}s")
        health_ms = [seconds * 1000 for _, seconds in health]
        print(f"/health during load: {len(health)} probes, {sum(1 for ok, _ in health if not ok)} failed, "
              f"p50 {percentile(health_ms, 50):.0f} ms, p95 {percentile(health_ms, 95):.0f} ms, max {max(health_ms):.0f} ms")
        print(f"threads: {threads_before} idle -> {peak_threads[0]} peak"
              + (f"   RSS: {rss_before:.0f} MB -> {rss_mb():.0f} MB" if rss_before else ""))
        return results

    print(f"Python {sys.version.split()[0]}, pool/limit settings: "
          f"concurrent generations={getattr(llm_config, 'max_concurrent_generations', lambda: 'not limited')()}, "
          f"per-user rate={getattr(llm_config, 'query_rate_limit', lambda: 'not limited')()}")
    users = make_users(args.users)
    scenario(f"1. {args.users} users x {args.per_user} concurrent queries", [u for u in users for _ in range(args.per_user)])
    single = make_users(1)[0]
    scenario(f"2. ONE user fires {args.flood} concurrent queries", [single] * args.flood)
    server.should_exit = True


if __name__ == "__main__":
    main()
