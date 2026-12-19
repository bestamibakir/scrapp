"""Command line entry point: argument parsing, wiring, error to exit-code mapping."""
import argparse
import asyncio
import sys
import traceback
from pathlib import Path

from scraper.config import ConfigError, load_job, load_settings
from scraper.log import configure_console, mask_secret
from scraper.metrics import render_table
from scraper.runner import RunOptions, Runner, SchemaChangedError, StateExistsError


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="scraper")
    run = p.add_subparsers(dest="command", required=True).add_parser("run", help="bir görevi çalıştır")
    run.add_argument("job")
    g = run.add_mutually_exclusive_group()
    g.add_argument("--resume", action="store_true")
    g.add_argument("--fresh", action="store_true")
    run.add_argument("--max-pages", type=int)
    run.add_argument("--dry-run", action="store_true")
    run.add_argument("--log-level", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    return p


def _err(msg: str) -> None:
    print(msg, file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    configure_console()
    args = _parser().parse_args(argv)
    try:
        job = load_job(Path(args.job))
        settings = load_settings()
        if args.log_level:
            settings = settings.model_copy(update={"log_level": args.log_level})
        opts = RunOptions(resume=args.resume, fresh=args.fresh, dry_run=args.dry_run,
                          max_pages=args.max_pages, state_dir=Path("state"), log_dir=Path("logs"))
        result = asyncio.run(Runner(job, settings, opts, base_dir=Path.cwd()).run())
    except ConfigError as e:
        _err(str(e))
        return 2
    except StateExistsError as e:
        _err(f"Bu görev için önceki bir çalışma kaydı var ({e.state_path}). "
             "Devam etmek için --resume, sıfırdan başlamak için --fresh kullanın.")
        return 3
    except SchemaChangedError:
        _err("Görevin sütunları değişmiş; --resume kullanılamaz. --fresh ile yeni bir CSV'ye başlayın.")
        return 3
    except Exception as e:
        _err(f"Hata: {mask_secret(str(e))}")
        if args.log_level == "DEBUG":
            _err(mask_secret(traceback.format_exc()))
        return 1
    print(render_table(result.summary))
    if result.interrupted:
        _err(f"Durduruldu. Kaldığı yerden devam etmek için: scraper run {args.job} --resume")
        return 130
    return 0
