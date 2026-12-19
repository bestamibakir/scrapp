import os
import subprocess
import sys
from pathlib import Path

import pytest

from scraper.config import load_job


@pytest.mark.parametrize("path", sorted(Path("jobs").glob("*.yaml")))
def test_example_jobs_validate(path):
    load_job(path)


def test_example_engines():
    assert load_job(Path("jobs/example_scroll.yaml")).effective_engine("quotes") == "browser"
    assert load_job(Path("jobs/example_cloudflare.yaml")).effective_engine("challenge") == "auto"


# "\r\r\n" is what Path.write_text made of "\r\n" on Windows: blank rows must not count
@pytest.mark.parametrize("eol", [b"\r\n", b"\r\r\n"])
def test_check_csv_script(tmp_path, eol):
    (tmp_path / "a.csv").write_bytes("\ufeffh".encode("utf-8") + eol + b"bypassed!" + eol)
    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}   # a captured stdout on Windows: printing "satır" must not crash
    ok = subprocess.run([sys.executable, "tests/smoke/check_csv.py", str(tmp_path / "*.csv"), "1", "bypassed"], env=env).returncode
    bad = subprocess.run([sys.executable, "tests/smoke/check_csv.py", str(tmp_path / "*.csv"), "2"], env=env).returncode
    assert (ok, bad) == (0, 1)
