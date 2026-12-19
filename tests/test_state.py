import time

import pytest

from scraper.state import Completion, NewRequest, StateStore, fingerprint


def test_fingerprint_canonicalizes():
    assert fingerprint("https://e.com/p?b=2&a=1#x", "detail") == fingerprint("https://e.com/p?a=1&b=2", "detail")
    assert fingerprint("https://e.com/p", "detail") != fingerprint("https://e.com/p", "listing")


def test_add_claim_order_and_duplicates(tmp_path):
    s = StateStore(tmp_path / "s.sqlite")
    assert s.add([NewRequest("https://e.com/1", "d", 0), NewRequest("https://e.com/2", "d", 0), NewRequest("https://e.com/1#f", "d", 0)]) == 2
    assert s.claim_next(time.time()).url == "https://e.com/1"
    assert s.claim_next(time.time()).url == "https://e.com/2" and s.claim_next(time.time()) is None and not s.is_idle()
    s.close()


def test_complete_many_is_atomic(tmp_path):
    s = StateStore(tmp_path / "s.sqlite"); s.add([NewRequest("https://e.com/1", "d", 0)]); r = s.claim_next(time.time())
    bad = Completion(r.fp, [NewRequest("https://e.com/c", "d", 1)], ["k1", None])  # None key -> sqlite error
    with pytest.raises(Exception): s.complete_many([bad])
    assert not s.has_seen("k1") and s.counts().get("pending", 0) == 0 and s.counts()["in_progress"] == 1
    s.complete_many([Completion(r.fp, [NewRequest("https://e.com/c", "d", 1)], ["k1"])])
    assert s.has_seen("k1") and s.counts() == {"done": 1, "pending": 1}
    s.close()


def test_reschedule_and_next_wakeup(tmp_path):
    s = StateStore(tmp_path / "s.sqlite"); s.add([NewRequest("https://e.com/1", "d", 0)]); r = s.claim_next(100.0)
    s.reschedule(r.fp, 1, 150.0, "browser", {"solve_cf": True}, "status:403")
    assert s.claim_next(120.0) is None and s.next_wakeup() == 150.0
    r2 = s.claim_next(150.0); assert (r2.attempts, r2.engine, r2.meta) == (1, "browser", {"solve_cf": True})
    s.close()


def test_reset_in_progress_and_run_kv_survive_reopen(tmp_path):
    p = tmp_path / "sub" / "s.sqlite"; s = StateStore(p); s.add([NewRequest("https://e.com/1", "d", 0)]); s.claim_next(time.time())
    s.set_run("schema_hash", "h"); s.close()
    s = StateStore(p); assert s.reset_in_progress() == 1 and s.get_run("schema_hash") == "h"
    assert s._conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"  # test-only access
    s.close()


def test_finish_and_merge_seen():
    s = StateStore(":memory:"); s.add([NewRequest("https://e.com/1", "d", 0)]); r = s.claim_next(0)
    s.finish(r.fp, "skipped", "robots"); s.merge_seen(["a", "a", "b"])
    assert s.counts() == {"skipped": 1} and s.has_seen("a") and s.is_idle() and s.next_wakeup() is None
    s.close()


def test_updated_at_is_wall_clock_float():
    s = StateStore(":memory:")
    def stamp(fp):
        v = s._conn.execute("SELECT updated_at FROM requests WHERE fp=?", (fp,)).fetchone()[0]
        s._conn.execute("UPDATE requests SET updated_at=NULL WHERE fp=?", (fp,))
        assert isinstance(v, float) and abs(v - time.time()) < 5
    reqs = [NewRequest(f"https://e.com/{i}", "d", 0) for i in range(3)]
    s.add(reqs); [stamp(fingerprint(r.url, r.page)) for r in reqs]
    a, b, c = (s.claim_next(0) for _ in range(3))
    s.complete_many([Completion(a.fp, [], [])]); stamp(a.fp)
    s.reschedule(b.fp, 1, 0, None, {}, "e"); stamp(b.fp)
    s.finish(c.fp, "failed", "x"); stamp(c.fp)
    s.close()


def test_requeue_failed_keeps_terminal_reasons():
    s = StateStore(":memory:"); reasons = ["status:403", "http_500", "timeout", "http_404", "http_401", "captcha_unsolved", "http_403"]
    s.add([NewRequest(f"https://e.com/{i}", "d", 0) for i in range(len(reasons))])
    for r in reasons:
        row = s.claim_next(0); s.reschedule(row.fp, 3, 0, "browser", {}, r); row = s.claim_next(0); s.finish(row.fp, "failed", r)
    assert s.requeue_failed([403, 429, 503]) == 4   # status:403, http_500, timeout and http_403 (a block status) come back
    back = {r[0]: r[1:] for r in s._conn.execute("SELECT error, status, attempts, next_try_at FROM requests")}
    assert back["http_500"] == ("pending", 0, 0)
    assert {e for e, (st, *_) in back.items() if st == "failed"} == {"http_404", "http_401", "captcha_unsolved"}
    s.close()
