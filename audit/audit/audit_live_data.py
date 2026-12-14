"""
READ-ONLY audit helper. Run on the machine that holds the real database:
    python audit_live_data.py path/to/knowledge.db [filename-fragment] [quote-fragment]
Opens SQLite with mode=ro, writes nothing. Prints (1) the chunk(s) holding the quote, the neighbouring chunk and page, whether the chunk ends inside the
sentence, how the investigation sentence splitter sees it; (2) for the latest investigations, the mode and retrieval counts the report recorded.
"""
import json, re, sqlite3, sys

db = sys.argv[1] if len(sys.argv) > 1 else "src/backend/data/knowledge.db"
fname = (sys.argv[2] if len(sys.argv) > 2 else "controlled_attendance_policy_75_percent").lower()
frag = (sys.argv[3] if len(sys.argv) > 3 else "to qualify for that course").lower()
c = sqlite3.connect(f"file:{db}?mode=ro", uri=True); c.row_factory = sqlite3.Row
flat = lambda t: re.sub(r"\s+", " ", t or "").strip()

print("== 1. source text ==")
for d in c.execute("select document_id, filename, file_type, page_count, chunk_count from documents where lower(filename) like ?", (f"%{fname}%",)):
    print("document", dict(d))
    for ch in c.execute("select chunk_id, chunk_index, page_number, word_count, text from chunks where document_id=? order by chunk_index", (d["document_id"],)):
        t = flat(ch["text"]); at = t.lower().find(frag)
        if at < 0: continue
        end = at + len(frag)
        print(f"\n chunk {ch['chunk_index']} page {ch['page_number']} words {ch['word_count']}; fragment at char {at}/{len(t)} -> {'chunk ENDS here' if len(t)-end < 3 else 'text continues ' + str(len(t)-end) + ' chars'}")
        print(" before:", t[max(0, at-200):at]); print(" after :", t[end:end+300] or "(nothing - end of chunk)")
        nxt = c.execute("select chunk_index, page_number, text from chunks where document_id=? and chunk_index=?", (d["document_id"], ch["chunk_index"]+1)).fetchone()
        if nxt: print(f" next chunk {nxt['chunk_index']} page {nxt['page_number']} starts:", flat(nxt['text'])[:200])
        try:
            sys.path.insert(0, "src/backend")
            from investigations import semantic
            for s in semantic.sentences(ch["text"]):
                if frag in s.lower(): print(" sentence as the engine sees it:", repr(s), "| cut off:", semantic.is_cut_off(s, ch["text"]))
        except Exception as e:
            print(" (engine not importable here:", e, ")")

print("\n== 2. what recent investigation reports recorded ==")
try:
    for r in c.execute("select investigation_id, created_at, question, report from investigations order by created_at desc limit 5"):
        rep = json.loads(r["report"]); ret = rep.get("retrieval") or {}
        print(r["created_at"], "mode:", rep.get("mode"), "|", r["question"][:60])
        print("  limits:", ret.get("limits"), "selected:", ret.get("passages_selected"), "retrieved:", ret.get("passages_retrieved"), "skipped:", ret.get("passages_skipped"), "not_relevant:", ret.get("passages_not_relevant"))
        for k, v in (ret.get("scopes") or {}).items(): print("  scope", k, v)
    for r in c.execute("select investigation_id, round_no, kind, question from investigation_rounds order by created_at desc limit 5"): print(" round", dict(r))
except sqlite3.OperationalError as e:
    print("no investigations table here:", e)
