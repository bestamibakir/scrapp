import csv
import io
import os
from datetime import datetime

import pytest

from scraper.config import OutputConfig
from scraper.exporters.base import format_row, format_value, row_key
from scraper.exporters.console import ConsoleExporter
from scraper.exporters.csv_exporter import CsvExporter, recover_csv, resolve_new_path

COLS = ["title", "tags", "_url"]
def mk(tmp_path, **kw): return OutputConfig(**({"dir": str(tmp_path), "filename": "{job}.csv"} | kw))
def rows(*titles): return [format_row({"title": t, "tags": ["a", "b"], "_url": f"u/{t}"}, COLS, OutputConfig()) for t in titles]

def test_format_value_rules():
    c = OutputConfig()
    assert format_value(None, c) == "" and format_value(["a", "b"], c) == "a | b"
    assert format_value(["a", "b"], OutputConfig(list_mode="json")) == '["a", "b"]'
    assert format_value({"k": "ş"}, c) == '{"k": "ş"}' and format_value(True, c) == "true"
    assert format_value("=HYPERLINK(1)", c) == "'=HYPERLINK(1)" and format_value("+90 532 000", c) == "'+90 532 000"
    assert format_value("-5", c) == "-5" and format_value("-1.234,50", c) == "-1.234,50"

def test_new_file_header_bom_turkish(tmp_path):
    e = CsvExporter(mk(tmp_path), COLS, "j"); e.open(resume=False); e.write(rows("Işık")); e.flush(); e.close()
    raw = (tmp_path / "j.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbftitle;tags;_url\r\n") and raw.count(b"\xef\xbb\xbf") == 1
    assert "Işık;a | b;u/Işık" in raw.decode("utf-8-sig")

def test_values_with_delimiter_quotes_newlines_roundtrip(tmp_path):
    tricky = format_row({"title": 'a;b "c"\nd', "tags": [], "_url": "u"}, COLS, OutputConfig())
    e = CsvExporter(mk(tmp_path), COLS, "j"); e.open(False); e.write([tricky]); e.flush(); e.close()
    back = list(csv.DictReader((tmp_path / "j.csv").open(encoding="utf-8-sig", newline=""), delimiter=";"))
    assert back == [tricky]

def test_resume_appends_without_header_or_second_bom(tmp_path):
    e = CsvExporter(mk(tmp_path), COLS, "j"); e.open(False); e.write(rows("A")); e.flush(); e.close()
    e2 = CsvExporter(mk(tmp_path), COLS, "j", paths=e.paths); e2.open(resume=True); e2.write(rows("B")); e2.flush(); e2.close()
    raw = (tmp_path / "j.csv").read_bytes(); assert raw.count(b"title;") == 1 and raw.count(b"\xef\xbb\xbf") == 1

def test_flush_due_by_rows_and_seconds(tmp_path, monkeypatch):
    calls = []; monkeypatch.setattr(os, "fsync", lambda fd: calls.append(fd))
    t = [0.0]; e = CsvExporter(mk(tmp_path, flush_rows=2, flush_seconds=5), COLS, "j", clock=lambda: t[0]); e.open(False)
    e.write(rows("A")); assert not e.flush_due()
    t[0] = 5.0; assert e.flush_due(); e.flush(); assert len(calls) == 1
    e.write(rows("B", "C")); assert e.flush_due()

def test_rotation_creates_part_files(tmp_path):
    e = CsvExporter(mk(tmp_path, rotate_rows=2), COLS, "j"); e.open(False); e.write(rows("A", "B", "C", "D", "E")); e.flush(); e.close()
    assert [p.name for p in e.paths] == ["j.csv", "j_part002.csv", "j_part003.csv"]
    assert all(p.read_text(encoding="utf-8-sig").startswith("title;") for p in e.paths)

def test_resume_keeps_rotation_count(tmp_path):
    e = CsvExporter(mk(tmp_path, rotate_rows=2), COLS, "j"); e.open(False); e.write(rows("A")); e.flush(); e.close()
    e2 = CsvExporter(mk(tmp_path, rotate_rows=2), COLS, "j", paths=e.paths); e2.open(True); e2.write(rows("B", "C")); e2.flush(); e2.close()
    assert [p.name for p in e2.paths] == ["j.csv", "j_part002.csv"]

@pytest.mark.parametrize("tail", [b"Yar;ar", b'"yar\r\nim'])
def test_recover_truncates_partial_tail(tmp_path, tail):
    e = CsvExporter(mk(tmp_path), COLS, "j"); e.open(False); e.write(rows("A", "B")); e.flush(); e.close()
    with open(e.paths[0], "ab") as f: f.write(tail)
    assert recover_csv(e.paths, COLS, mk(tmp_path, dedup_key=["title"])) == {"A", "B"}
    assert e.paths[0].read_bytes().endswith(b"u/B\r\n")

def test_recover_missing_and_header_only(tmp_path):
    e = CsvExporter(mk(tmp_path), COLS, "j"); e.open(False); e.flush(); e.close()
    assert recover_csv([tmp_path / "nope.csv", *e.paths], COLS, mk(tmp_path)) == set()

def test_resolve_new_path_suffix_on_conflict(tmp_path):
    (tmp_path / "j_2026-12-19.csv").write_text("x", encoding="utf-8")
    assert resolve_new_path(mk(tmp_path, filename="{job}_{date}.csv"), "j", datetime(2026, 12, 19)).name == "j_2026-12-19_2.csv"

def test_row_key(): r = rows("A")[0]; assert row_key(r, []) == "u/A" and row_key(r, ["title", "tags"]) == "A\x1fa | b"

def test_console_exporter_prints_table():
    s = io.StringIO(); e = ConsoleExporter(COLS, s); e.open(False); e.write(rows("A" * 60)); e.flush()
    assert "title" in s.getvalue() and "A" * 39 + "…" in s.getvalue()

def test_crash_after_rotation_recovers_and_resumes_into_parts(tmp_path):
    e = CsvExporter(mk(tmp_path, rotate_rows=2), COLS, "j"); e.open(False); e.write(rows("A", "B", "C")); e.flush(); e.close()
    saved = [e.paths[0]]  # runner only knew the first part
    with open(e.paths[1], "ab") as f: f.write(b"Tor")
    cfg = mk(tmp_path, rotate_rows=2, dedup_key=["title"])
    assert recover_csv(saved, COLS, cfg) == {"A", "B", "C"}
    assert recover_csv([*saved, tmp_path / "gone.csv"], COLS, mk(tmp_path, dedup_key=["title"])) >= {"A", "B"}  # missing LAST path is skipped
    e2 = CsvExporter(cfg, COLS, "j", paths=saved); e2.open(True); e2.write(rows("D", "E")); e2.flush(); e2.close()
    assert [p.name for p in e2.paths] == ["j.csv", "j_part002.csv", "j_part003.csv"]
    back = [r["title"] for p in e2.paths for r in csv.DictReader(p.open(encoding="utf-8-sig", newline=""), delimiter=";")]
    assert back == ["A", "B", "C", "D", "E"]

def test_huge_field_recovers_and_resumes(tmp_path):
    e = CsvExporter(mk(tmp_path), COLS, "j"); e.open(False); e.write(rows("x" * 200_000)); e.flush(); e.close()
    assert len(recover_csv(e.paths, COLS, mk(tmp_path))) == 1
    e2 = CsvExporter(mk(tmp_path), COLS, "j", paths=e.paths); e2.open(True); e2.close()

def test_console_flush_due_when_buffered():
    e = ConsoleExporter(COLS, io.StringIO()); assert not e.flush_due()
    e.write(rows("A")); assert e.flush_due()


def test_row_key_falls_back_to_the_row_when_every_key_field_is_empty():
    a = {"title": "", "tags": "x", "_url": "u", "_scraped_at": "t1"}
    assert row_key(a, ["title"]) != row_key(dict(a, tags="y"), ["title"])   # distinct rows are not dropped as duplicates
    assert row_key(a, ["title"]) == row_key(dict(a, _scraped_at="t2"), ["title"])   # a re-scrape after a crash still dedups
