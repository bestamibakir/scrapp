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


def test_check_csv_script(tmp_path):
    (tmp_path / "a.csv").write_text("\ufeffh\r\nbypassed!\r\n", encoding="utf-8")
    ok = subprocess.run([sys.executable, "tests/smoke/check_csv.py", str(tmp_path / "*.csv"), "1", "bypassed"]).returncode
    bad = subprocess.run([sys.executable, "tests/smoke/check_csv.py", str(tmp_path / "*.csv"), "2"]).returncode
    assert (ok, bad) == (0, 1)
