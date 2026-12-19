import subprocess
import sys

import pytest
import yaml
from conftest import local_job

from scraper.cli import main
from scraper.config import load_settings


def write_job(local_site, tmp_path):
    p = tmp_path / "job.yaml"
    p.write_text(yaml.safe_dump(local_job(local_site, tmp_path).model_dump(mode="json"),
                                allow_unicode=True), encoding="utf-8")
    return p


def test_run_success(local_site, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["run", str(write_job(local_site, tmp_path))]) == 0
    assert "Özet" in capsys.readouterr().out and list((tmp_path / "output").glob("*.csv"))


def test_config_error_exit_2(tmp_path, capsys):
    p = tmp_path / "bad.yaml"
    p.write_text("name: Kötü\n", encoding="utf-8")
    assert main(["run", str(p)]) == 2 and "Görev dosyası geçersiz" in capsys.readouterr().err


def test_state_exists_exit_3(local_site, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    p = write_job(local_site, tmp_path)
    main(["run", str(p)])
    assert main(["run", str(p)]) == 3 and "--resume" in capsys.readouterr().err


def test_resume_and_fresh_are_exclusive(tmp_path):
    with pytest.raises(SystemExit) as e:
        main(["run", "x.yaml", "--resume", "--fresh"])
    assert e.value.code == 2


def test_python_m_scraper_help():
    assert subprocess.run([sys.executable, "-m", "scraper", "--help"], capture_output=True).returncode == 0


def test_empty_proxy_pool_exit_2(local_site, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path); monkeypatch.setattr("scraper.cli.load_settings", lambda: load_settings({}))
    p = tmp_path / "job.yaml"
    job = local_job(local_site, tmp_path, **{"proxy.pool": "isp"}).model_dump(mode="json")
    p.write_text(yaml.safe_dump(job, allow_unicode=True), encoding="utf-8")
    assert main(["run", str(p)]) == 2 and "PROXIES_ISP" in capsys.readouterr().err and not (tmp_path / "state").exists()
