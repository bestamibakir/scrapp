import io
import json
import sys

from scraper.log import configure_console, mask_secret, setup_logging


def test_mask_secret():
    assert mask_secret("http://user:pa:ss@1.2.3.4:8000") == "http://***:***@1.2.3.4:8000"
    assert mask_secret("socks5://u:p@h:1 ve http://x:y@z") == "socks5://***:***@h:1 ve http://***:***@z"
    assert mask_secret("http://1.2.3.4:8000/a?b=c") == "http://1.2.3.4:8000/a?b=c"


def test_json_log_masks_proxy(tmp_path):
    log = setup_logging("INFO", "json", tmp_path / "l.log")
    log.info("fetch http://u:p@h:1 failed", extra={"proxy": "http://u:p@h:1", "url": "https://e.com", "attempt": 2})
    for h in log.handlers:
        h.flush()
    line = json.loads((tmp_path / "l.log").read_text(encoding="utf-8").strip().splitlines()[-1])
    assert line["proxy"] == "http://***:***@h:1" and "u:p" not in line["msg"] and line["attempt"] == 2


def test_configure_console_survives_cp1252(monkeypatch):
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    configure_console()
    print("şığ")
    sys.stdout.flush()
    assert raw.getvalue().decode("utf-8").replace("\r\n", "\n") == "şığ\n"


def test_mask_secret_password_with_at():
    assert mask_secret("http://u:p@ss@h:1") == "http://***:***@h:1"


def test_text_log_masks_traceback(tmp_path):
    log = setup_logging("INFO", "text", tmp_path / "t.log")
    try:
        raise RuntimeError("proxy http://u:secret@h:1 refused")
    except RuntimeError:
        log.exception("boom")
    for h in log.handlers:
        h.flush()
    assert "secret" not in (tmp_path / "t.log").read_text(encoding="utf-8")
