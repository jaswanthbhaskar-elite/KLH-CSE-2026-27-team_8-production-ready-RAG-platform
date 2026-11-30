"""
Offline retrieval-quality evaluation.

    python tools/retrieval_eval.py                       # print the report
    python tools/retrieval_eval.py --out report.md       # write it
    python tools/retrieval_eval.py --json results.json   # machine-readable results

What it does: loads the SYNTHETIC dataset tests/golden/retrieval_eval.json, stores its documents in a THROWAWAY
database and index folder (a temp directory, never backend/data), builds the indexes with the production code, and runs
every question through the production RetrievalService (real RBAC, real scope filtering, real ranking). It only READS
the production relevance floor (RAG_MIN_SCORE); it changes no threshold and no ranking.

The default embedder is the test BagOfWordsEmbedder: deterministic, offline, free, but LEXICAL (hashed word counts),
not semantic. Results therefore describe the retrieval pipeline with that stand-in, not the production MiniLM model
and not production accuracy. `--embedder sentence-transformers` runs the real model only if it is already cached
locally (HF_HUB_OFFLINE=1 is forced, so nothing is downloaded); it is not used by tests.

Reuses: grounding.evalkit.clopper_pearson, tools/grounding_eval.py table helpers, tests/fake_embedder.py and
tests/retrieval_helpers.py (document seeding through the production chunker).
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import statistics
import sys
import tempfile
import uuid
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from grounding.evalkit import clopper_pearson  # noqa: E402
from grounding_eval import ci, pct, table  # noqa: E402  (existing report helpers)

DATASET = BACKEND / "tests" / "golden" / "retrieval_eval.json"
KS = (1, 3, 5, 10)
PRODUCTION_K = 5            # /query calls retrieve() with the default top_k
DEPTH = 20                  # retrieve this many once; every smaller K is a prefix of the same ranking
ANSWERABLE = ("retrieve", "retrieve_in_scope_only")
ABSENT = ("no_evidence", "no_relevant_evidence_in_scope")
SWEEP = (0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.50)


# ----------------------------------------------------------------------------------------------- pure metric helpers

def normalise(text: str) -> str:
    return re.sub(r"[\W_]+", " ", text.lower()).strip()


def contains(chunk_text: str, snippet: str) -> bool:
    return f" {normalise(snippet)} " in f" {normalise(chunk_text)} "


def first_rank(ranks: list[int | None]) -> int | None:
    found = [r for r in ranks if r is not None]
    return min(found) if found else None


def hit_at_k(rank: int | None, k: int) -> bool:
    return rank is not None and rank <= k


def recall_at_k(item_ranks: list[int | None], k: int) -> float:
    """Share of a question's evidence items that appear within the top k (1.0 when it has none)."""
    return sum(1 for r in item_ranks if hit_at_k(r, k)) / len(item_ranks) if item_ranks else 1.0


def reciprocal_rank(rank: int | None) -> float:
    return 0.0 if rank is None else 1.0 / rank


def mean(values) -> float:
    values = list(values)
    return sum(values) / len(values) if values else 0.0


# ----------------------------------------------------------------------------------------------- environment

def load_dataset(path: Path = DATASET) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if "SYNTHETIC" not in data.get("_label", ""):
        raise ValueError("the dataset must be labelled SYNTHETIC")
    return data


def dataset_digest(path: Path = DATASET) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


def _stat_tree(path: Path) -> list[tuple]:
    if not path.exists():
        return []
    if path.is_file():
        s = path.stat()
        return [(str(path.name), s.st_size, s.st_mtime_ns)]
    return sorted((str(p.relative_to(path)), p.stat().st_size, p.stat().st_mtime_ns) for p in path.rglob("*") if p.is_file())


@contextlib.contextmanager
def throwaway_environment():
    """Point the database and index folder at a temp directory for the duration; restore everything afterwards."""
    import database
    from retrieval import config as retrieval_config

    saved = {k: os.environ.get(k) for k in ("KNOWLEDGE_DB_PATH", "RETRIEVAL_INDEX_DIR")}
    with tempfile.TemporaryDirectory(prefix="retrieval_eval_") as tmp:
        db_path, index_dir = Path(tmp) / "eval.db", Path(tmp) / "index"
        real = [database.DEFAULT_DB_PATH.resolve(), retrieval_config.DEFAULT_INDEX_DIR.resolve()]
        if db_path.resolve() in real or index_dir.resolve() in real:
            raise RuntimeError("refusing to run against the production database or index")
        os.environ["KNOWLEDGE_DB_PATH"], os.environ["RETRIEVAL_INDEX_DIR"] = str(db_path), str(index_dir)
        try:
            yield db_path, index_dir
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


_FUNCTION_WORDS = frozenset("""a an the is are was were be been of for to in on at by with and or what which who whom whose when
where how do does did can could may might should shall will would must has have had i me my we our you your it its this that
these those there their they them as from than then not no any all each every per""".split())


def make_embedder(kind: str):
    if kind in ("bow", "bow-content"):
        import zlib

        import numpy as np
        from fake_embedder import _WORD, BagOfWordsEmbedder
        from retrieval.embedder import to_unit_matrix

        if kind == "bow":
            return BagOfWordsEmbedder()

        class ContentWordEmbedder(BagOfWordsEmbedder):
            """The same hashed word counts with function words dropped: still lexical, but less dominated by 'the/is/what'."""

            def __init__(self):
                super().__init__(model_name="eval/bag-of-content-words")

            def embed_texts(self, texts):
                self.calls += 1
                matrix = np.zeros((len(texts), self._dimension), dtype=np.float32)
                for row, text in enumerate(texts):
                    for word in _WORD.findall(text.lower()):
                        if word not in _FUNCTION_WORDS:
                            matrix[row, zlib.crc32(word.encode()) % self._dimension] += 1.0
                return to_unit_matrix(matrix, expected_dimension=self._dimension)

        return ContentWordEmbedder()
    os.environ["HF_HUB_OFFLINE"] = "1"       # never download
    from retrieval.embedder import SentenceTransformerEmbedder
    embedder = SentenceTransformerEmbedder()
    embedder.embed_texts(["warm up"])         # fails now, clearly, if the model is not cached locally
    return embedder


# ----------------------------------------------------------------------------------------------- running the questions

def _evaluate_question(service, q: dict, doc_of: dict, floor: float) -> dict:
    from retrieval.errors import RetrievalAuthorizationError

    rec = {"id": q["id"], "category": q["category"], "outcome": q["expected_outcome"], "question": q["question"],
           "role": q["role"], "scopes": q["scopes"], "ok": False, "reason": "", "hits": []}
    try:
        result = service.retrieve(role=q["role"], purpose=q["purpose"], requested_scopes=q["scopes"],
                                  question=q["question"], top_k=DEPTH)
    except RetrievalAuthorizationError as error:
        rec["denied_stage"] = error.stage
        rec["ok"] = q["expected_outcome"] == "denied" and error.stage == q.get("denied_stage")
        rec["reason"] = "" if rec["ok"] else f"denied at {error.stage}, expected {q['expected_outcome']}/{q.get('denied_stage')}"
        return rec
    except Exception as error:  # noqa: BLE001 - one broken question must not hide the others
        rec["reason"] = f"error: {type(error).__name__}"
        return rec

    expected_docs = {e["doc"] for e in q["evidence"]} | set(q["candidates"])
    acceptable = expected_docs | set(q["acceptable_docs"])
    forbidden = set(q["forbidden_docs"])
    for rank, hit in enumerate(result.hits, 1):
        key = doc_of.get(hit.document_id, "?")
        rec["hits"].append({
            "rank": rank, "doc": key, "scope": hit.knowledge_scope, "score": round(float(hit.score), 4),
            "relevant": any(e["doc"] == key and contains(hit.text, e["snippet"]) for e in q["evidence"]),
            "acceptable": key in acceptable, "forbidden": key in forbidden or hit.knowledge_scope not in q["scopes"],
            "above_floor": hit.score >= floor, "text": hit.text})
    hits = rec["hits"]
    top = hits[:PRODUCTION_K]
    rec["item_ranks"] = [first_rank([h["rank"] for h in hits if h["doc"] == e["doc"] and contains(h["text"], e["snippet"])])
                         for e in q["evidence"]]
    rec["doc_rank"] = first_rank([h["rank"] for h in hits if h["doc"] in expected_docs])
    rec["first_rank"] = first_rank(rec["item_ranks"])
    rec["irrelevant_top5"] = sum(1 for h in top if not h["acceptable"])
    rec["relevant_chunks_top5"] = sum(1 for h in top if h["relevant"])
    rec["above_floor_top5"] = sum(1 for h in top if h["above_floor"])
    rec["top_score"] = hits[0]["score"] if hits else 0.0
    rec["leaks"] = [h["doc"] for h in hits if h["forbidden"]]
    rec["distinct_docs_top5"] = len({h["doc"] for h in top})
    cands = set(q["candidates"])
    rec["candidates_found_top5"] = sorted(cands & {h["doc"] for h in top})
    rec["candidates_total"] = len(cands)

    o = q["expected_outcome"]
    if rec["leaks"]:
        rec["reason"] = "forbidden document or scope returned: " + ", ".join(sorted(set(rec["leaks"])))
    elif o in ANSWERABLE:
        rec["ok"] = hit_at_k(rec["first_rank"], PRODUCTION_K)
        if not rec["ok"]:
            rec["reason"] = ("evidence first found at rank %d (beyond top %d)" % (rec["first_rank"], PRODUCTION_K)
                             if rec["first_rank"] else "evidence not in the top %d retrieved" % DEPTH)
    elif o == "no_evidence":
        rec["ok"] = rec["above_floor_top5"] == 0
        if not rec["ok"]:
            rec["reason"] = f"{rec['above_floor_top5']} of the top {PRODUCTION_K} chunks pass the relevance floor (best {rec['top_score']:.2f}, {hits[0]['doc']})"
    elif o == "no_relevant_evidence_in_scope":
        rec["ok"] = rec["relevant_chunks_top5"] == 0
        if not rec["ok"]:
            rec["reason"] = "the out-of-scope evidence was returned"
    elif o == "multiple_candidates":
        rec["ok"] = bool(rec["candidates_found_top5"])
        if not rec["ok"]:
            rec["reason"] = "no candidate document in the top %d" % PRODUCTION_K
    elif o == "denied":
        rec["reason"] = "retrieval was not denied"
    return rec


def run_evaluation(dataset: dict | None = None, embedder_kind: str = "bow", chunk_size: int | None = None,
                   overlap: int | None = None) -> dict:
    import database
    from llm import config as llm_config
    from retrieval import builder, config as retrieval_config
    from retrieval.service import RetrievalService
    from retrieval_helpers import seed_document

    data = dataset or load_dataset()
    size = chunk_size or data["chunking"]["chunk_size_words"]
    lap = data["chunking"]["overlap_words"] if overlap is None else overlap
    floor = llm_config.min_score()
    embedder = make_embedder(embedder_kind)

    real_db = database.DEFAULT_DB_PATH
    real_before = (_stat_tree(real_db), _stat_tree(retrieval_config.DEFAULT_INDEX_DIR))

    with throwaway_environment() as (db_path, index_dir):
        database.init_db()
        doc_of, chunk_counts = {}, {}
        for d in data["documents"]:
            document_id = str(uuid.uuid5(uuid.NAMESPACE_URL, "retrieval-eval/" + d["key"]))   # stable ids -> stable ties
            _, chunks = seed_document(d["scope"], d["filename"], text=d["text"], chunk_size=size, overlap=lap,
                                      document_id=document_id)
            doc_of[document_id] = d["key"]
            chunk_counts[d["key"]] = len(chunks)
        builder.build_indexes(embedder, index_dir)
        service = RetrievalService(lambda: embedder, index_dir=index_dir)
        records = [_evaluate_question(service, q, doc_of, floor) for q in data["questions"]]

    real_after = (_stat_tree(real_db), _stat_tree(retrieval_config.DEFAULT_INDEX_DIR))
    return {"records": records, "floor": floor, "embedder": getattr(embedder, "model_name", embedder_kind),
            "chunk_size": size, "overlap": lap, "chunks": chunk_counts, "digest": dataset_digest(),
            "production_files_unchanged": real_before == real_after,
            "metrics": compute_metrics(records, floor)}


# ----------------------------------------------------------------------------------------------- aggregation

def compute_metrics(records: list[dict], floor: float) -> dict:
    ans = [r for r in records if r["outcome"] in ANSWERABLE and "item_ranks" in r]
    m = {"answerable_n": len(ans)}
    for k in KS:
        m[f"hit@{k}"] = sum(1 for r in ans if hit_at_k(r["first_rank"], k))
        m[f"recall@{k}"] = mean(recall_at_k(r["item_ranks"], k) for r in ans)
        m[f"doc_hit@{k}"] = sum(1 for r in ans if hit_at_k(r["doc_rank"], k))
    m["mrr"] = mean(reciprocal_rank(r["first_rank"]) for r in ans)
    m["doc_mrr"] = mean(reciprocal_rank(r["doc_rank"]) for r in ans)
    m["irrelevant_top5_mean"] = mean(r["irrelevant_top5"] for r in ans)
    m["irrelevant_top5_share"] = mean(r["irrelevant_top5"] / PRODUCTION_K for r in ans)
    m["chunk_precision@5"] = mean(r["relevant_chunks_top5"] / PRODUCTION_K for r in ans)
    m["first_relevant_above_floor"] = sum(       # found in the top K the pipeline uses AND not removed by the floor
        1 for r in ans if hit_at_k(r["first_rank"], PRODUCTION_K)
        and next(h for h in r["hits"] if h["rank"] == r["first_rank"])["above_floor"])

    uns = [r for r in records if r["outcome"] == "no_evidence" and "hits" in r and r["hits"]]
    m["unsupported_n"] = len(uns)
    m["unsupported_pass_floor"] = sum(1 for r in uns if r["above_floor_top5"] > 0)
    m["unsupported_top_score_median"] = statistics.median([r["top_score"] for r in uns]) if uns else 0.0
    m["answerable_top_score_median"] = statistics.median([r["top_score"] for r in ans]) if ans else 0.0

    amb = [r for r in records if r["outcome"] == "multiple_candidates" and "hits" in r]
    m["ambiguous_n"] = len(amb)
    m["ambiguous_hit"] = sum(1 for r in amb if r["candidates_found_top5"])
    m["ambiguous_coverage"] = mean(len(r["candidates_found_top5"]) / max(1, r["candidates_total"]) for r in amb) if amb else 0.0
    m["ambiguous_distinct_docs_mean"] = mean(r["distinct_docs_top5"] for r in amb)

    scoped = [r for r in records if r["category"] == "scope_sensitive"]
    m["scope_n"] = len(scoped)
    m["scope_ok"] = sum(1 for r in scoped if r["ok"])
    m["scope_leaks"] = sum(len(r.get("leaks", [])) for r in records)
    den = [r for r in records if r["outcome"] == "denied"]
    m["denied_n"], m["denied_ok"] = len(den), sum(1 for r in den if r["ok"])

    sweep = []
    for t in SWEEP:
        kept = sum(1 for r in ans if r["first_rank"] and hit_at_k(r["first_rank"], PRODUCTION_K) and
                   next(h for h in r["hits"] if h["rank"] == r["first_rank"])["score"] >= t)
        leak = sum(1 for r in uns if any(h["score"] >= t for h in r["hits"][:PRODUCTION_K]))
        sweep.append({"floor": t, "answerable_kept": kept, "unsupported_leaking": leak})
    m["sweep"] = sweep
    return m


# ----------------------------------------------------------------------------------------------- report

def _fmt(x: float) -> str:
    return f"{x:.3f}"


def render_report(result: dict, dataset: dict) -> str:
    m, recs, floor = result["metrics"], result["records"], result["floor"]
    by_id = {q["id"]: q for q in dataset["questions"]}
    n = m["answerable_n"]
    out = []
    w = out.append
    w("# Retrieval quality evaluation report")
    w("")
    w("> **SYNTHETIC DATA, LEXICAL STAND-IN EMBEDDER.** The documents and questions are author-written; the default "
      "embedder hashes word counts (it is not the production semantic model). These numbers describe this pipeline on this "
      "small set only. They are **not** production accuracy and must not be quoted as such.")
    w("")
    w(f"- Dataset digest (sha256, first 16): `{result['digest']}`; {len(dataset['documents'])} documents, "
      f"{len(dataset['questions'])} questions")
    w(f"- Embedder: `{result['embedder']}`; chunking: {result['chunk_size']} words, overlap {result['overlap']} "
      f"(evaluation setting; production ingestion uses 500/50)")
    w(f"- Production relevance floor (read only, `RAG_MIN_SCORE`): **{floor}**; production top-K: **{PRODUCTION_K}**")
    w(f"- Production database and index files unchanged by this run: **{result['production_files_unchanged']}**")
    w("")
    w("## 1. Headline metrics (answerable questions)")
    w("")
    w(f"Answerable = outcome `retrieve` or `retrieve_in_scope_only` (n = {n}). A chunk is relevant when it is from the "
      "expected document and contains the evidence snippet.")
    w("")
    rows = []
    for k in KS:
        lo, hi = clopper_pearson(m[f"hit@{k}"], n)
        rows.append((k, f"{m[f'hit@{k}']}/{n} ({pct(m[f'hit@{k}'], n)})", f"[{100*lo:.0f}%, {100*hi:.0f}%]",
                     _fmt(m[f"recall@{k}"]), f"{m[f'doc_hit@{k}']}/{n}"))
    w(table(rows, ["K", "Hit@K (chunk)", "95% CI", "Recall@K (evidence items)", "Doc Hit@K"]))
    w("")
    w(f"- **MRR (chunk level): {_fmt(m['mrr'])}**; document-level MRR: {_fmt(m['doc_mrr'])}")
    w(f"- Irrelevant chunks in the top {PRODUCTION_K}: {m['irrelevant_top5_mean']:.2f} per question "
      f"({100*m['irrelevant_top5_share']:.0f}% of retrieved chunks); chunk precision@{PRODUCTION_K}: {_fmt(m['chunk_precision@5'])}")
    w(f"- Answerable questions whose evidence is in the top {PRODUCTION_K} AND at or above the production floor ({floor}): "
      f"{m['first_relevant_above_floor']}/{n} (what the later stages would actually receive)")
    w("")
    w("## 2. By category")
    w("")
    rows = []
    for cat in ("positive", "positive_paraphrase", "scope_sensitive"):
        rs = [r for r in recs if r["category"] == cat and r["outcome"] in ANSWERABLE and "item_ranks" in r]
        if rs:
            rows.append((cat, len(rs), sum(1 for r in rs if hit_at_k(r["first_rank"], 1)), sum(1 for r in rs if hit_at_k(r["first_rank"], 5)),
                         _fmt(mean(reciprocal_rank(r["first_rank"]) for r in rs)),
                         _fmt(mean(r["irrelevant_top5"] for r in rs))))
    w(table(rows, ["category", "n", "Hit@1", "Hit@5", "MRR", "irrelevant chunks in top 5 (mean)"]))
    w("")
    w("## 3. Missed or late evidence (answerable questions not found in the top 5)")
    w("")
    missed = [r for r in recs if r["outcome"] in ANSWERABLE and "item_ranks" in r and not hit_at_k(r["first_rank"], PRODUCTION_K)]
    if not missed:
        w("None.")
    for r in missed:
        w(f"- **{r['id']}** ({r['category']}) “{r['question']}” — {r['reason']}. Top 3: " +
          "; ".join(f"{h['doc']} {h['score']:.2f}" for h in r["hits"][:3]))
    late = [r for r in recs if r["outcome"] in ANSWERABLE and "item_ranks" in r and hit_at_k(r["first_rank"], PRODUCTION_K) and r["first_rank"] > 1]
    if late:
        w("")
        w("Found, but not first: " + "; ".join(f"{r['id']} (rank {r['first_rank']})" for r in late))
    w("")
    w("## 4. Unsupported questions (no document answers them)")
    w("")
    w(f"- {m['unsupported_pass_floor']}/{m['unsupported_n']} unsupported questions still have at least one chunk at or above the "
      f"floor {floor} in the top {PRODUCTION_K}, so the pipeline would carry weak evidence forward to the grounding gate.")
    w(f"- Median top-1 score: unsupported {m['unsupported_top_score_median']:.3f} vs answerable {m['answerable_top_score_median']:.3f}")
    w("")
    w(table([(r["id"], r["question"], r["hits"][0]["doc"] if r["hits"] else "-", f"{r['top_score']:.3f}",
              "yes" if r["above_floor_top5"] else "no")
             for r in recs if r["outcome"] == "no_evidence" and r["hits"]],
            ["id", "question", "top document", "top score", "passes floor"]))
    w("")
    w("Floor sweep (**report only**; the production floor is not changed): how a different floor would trade answerable "
      "questions kept against unsupported questions leaking.")
    w("")
    w(table([(s["floor"], f"{s['answerable_kept']}/{n}", f"{s['unsupported_leaking']}/{m['unsupported_n']}") for s in m["sweep"]],
            ["floor", "answerable kept (found in top 5 and above floor)", "unsupported with a chunk above floor"]))
    w("")
    w("## 5. Ambiguous questions")
    w("")
    w(f"- At least one candidate document in the top {PRODUCTION_K}: {m['ambiguous_hit']}/{m['ambiguous_n']}; "
      f"mean candidate coverage {_fmt(m['ambiguous_coverage'])}; mean distinct documents in the top {PRODUCTION_K}: "
      f"{m['ambiguous_distinct_docs_mean']:.1f}")
    w("")
    w(table([(r["id"], r["question"], f"{len(r['candidates_found_top5'])}/{r['candidates_total']}", r["distinct_docs_top5"])
             for r in recs if r["outcome"] == "multiple_candidates" and "hits" in r],
            ["id", "question", "candidates found", "distinct docs in top 5"]))
    w("")
    w("## 6. Document scopes")
    w("")
    w(f"- Forbidden or out-of-scope chunks returned (must be 0): **{m['scope_leaks']}**")
    w(f"- Denied requests refused at the expected stage: {m['denied_ok']}/{m['denied_n']}")
    w(f"- Scope-sensitive questions with the expected outcome: {m['scope_ok']}/{m['scope_n']}")
    w("")
    w(table([(r["id"], r["role"], ",".join(s.split("_")[0] for s in r["scopes"]), r["outcome"],
              "ok" if r["ok"] else "FAIL", r["reason"] or "-") for r in recs if r["category"] == "scope_sensitive"],
            ["id", "role", "scopes", "expected", "result", "note"]))
    w("")
    w("## 7. All failures")
    w("")
    fails = [r for r in recs if not r["ok"]]
    w(f"{len(fails)} of {len(recs)} questions did not meet their expected outcome (definitions per outcome are in the dataset header).")
    w("")
    for r in fails:
        w(f"- **{r['id']}** [{r['outcome']}] “{r['question']}” — {r['reason']}")
        for h in r["hits"][:3]:
            w(f"    - rank {h['rank']} {h['doc']} score {h['score']:.3f}{' (relevant)' if h['relevant'] else ''}: “{h['text'][:90]}…”")
    w("")
    w("## 8. Observed weaknesses (data-derived; recommendations are in docs/RETRIEVAL_RECOMMENDATIONS.md)")
    w("")
    para = [r for r in recs if r["category"] == "positive_paraphrase" and "item_ranks" in r]
    direct = [r for r in recs if r["category"] == "positive" and "item_ranks" in r]
    w(f"- Paraphrased questions: Hit@5 {sum(1 for r in para if hit_at_k(r['first_rank'], 5))}/{len(para)} vs direct wording "
      f"{sum(1 for r in direct if hit_at_k(r['first_rank'], 5))}/{len(direct)}.")
    w(f"- Rank 1 is not always the right chunk: Hit@1 {m['hit@1']}/{n} vs Hit@5 {m['hit@5']}/{n}.")
    w(f"- The score gap between answerable ({m['answerable_top_score_median']:.2f}) and unsupported "
      f"({m['unsupported_top_score_median']:.2f}) questions is the margin any floor has to work with.")
    w(f"- {m['unsupported_pass_floor']}/{m['unsupported_n']} unsupported questions pass the floor; abstention then depends on later stages.")
    w("")
    w("## 9. Limits of this evaluation")
    w("")
    w("Synthetic, author-written documents (12) and questions (%d); one author wrote both, so the questions are easier than "
      "real ones in wording but also lack real-document noise (tables, OCR errors, long PDFs). The default embedder is lexical. "
      "Chunk size is an evaluation setting. Small samples: read the confidence intervals, not just the point values. "
      "No claim is made about production accuracy." % len(dataset["questions"]))
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dataset", type=Path, default=DATASET)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--embedder", choices=("bow", "bow-content", "sentence-transformers"), default="bow")
    ap.add_argument("--chunk-size", type=int)
    ap.add_argument("--overlap", type=int)
    args = ap.parse_args(argv)
    data = load_dataset(args.dataset)
    try:
        result = run_evaluation(data, args.embedder, args.chunk_size, args.overlap)
    except Exception as error:  # noqa: BLE001
        print(f"evaluation could not run: {type(error).__name__}: {error}", file=sys.stderr)
        return 2
    report = render_report(result, data)
    if args.out:
        args.out.write_text(report, encoding="utf-8")
    else:
        print(report)
    if args.json:
        slim = {k: v for k, v in result.items() if k != "records"}
        slim["records"] = [{k: v for k, v in r.items() if k != "hits"} | {"hits": [{kk: vv for kk, vv in h.items() if kk != "text"} for h in r["hits"]]} for r in result["records"]]
        args.json.write_text(json.dumps(slim, indent=1), encoding="utf-8")
    return 0 if result["production_files_unchanged"] and result["metrics"]["scope_leaks"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
