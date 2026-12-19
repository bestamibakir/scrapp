"""Run counters, summary dict, console table and JSON output."""
from __future__ import annotations

import json
import math
import time
from collections import Counter
from datetime import datetime
from pathlib import Path


def _pct(sorted_vals: list[float], p: int) -> float:
    return sorted_vals[math.ceil(p / 100 * len(sorted_vals)) - 1] if sorted_vals else 0


class Metrics:
    def __init__(self, job: str, clock=time.monotonic, now=datetime.now):
        self.job, self._clock = job, clock
        self._start, self.started_at = clock(), now().isoformat(timespec="seconds")
        self._counts: Counter[str] = Counter()
        self._statuses: Counter[str] = Counter()
        self._skipped: Counter[str] = Counter()
        self._times: list[float] = []

    def count(self, name: str, n: int = 1) -> None:
        self._counts[name] += n

    def status(self, code: int) -> None:
        self._statuses[str(code)] += 1

    def skip(self, reason: str) -> None:
        self._skipped[reason] += 1

    def page_time(self, seconds: float) -> None:
        self._times.append(seconds)

    def summary(self, proxy_stats: list[dict]) -> dict:
        c, t = self._counts, sorted(self._times)
        return {
            "job": self.job, "started_at": self.started_at, "duration_s": round(self._clock() - self._start, 2),
            "pages": {"ok": c["pages_ok"], "failed": c["pages_failed"], "skipped": dict(self._skipped)},
            "items": {"written": c["items_written"], "duplicate": c["items_duplicate"],
                      "missing_required": c["items_missing_required"], "field_defaults": c["field_defaults"]},
            "statuses": dict(self._statuses),
            "blocked": c["blocked"], "captcha": c["captcha"], "cloudflare": c["cloudflare"],
            "escalations": c["escalations"], "retries": c["retries"],
            "page_time_s": {"avg": sum(t) / len(t) if t else 0, "p50": _pct(t, 50), "p95": _pct(t, 95)},
            "proxies": proxy_stats,
        }

    def write_json(self, path: Path, summary: dict) -> None:
        Path(path).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")


def render_table(s: dict) -> str:
    p, i, pt = s["pages"], s["items"], s["page_time_s"]
    proxies = ", ".join(f"{x['proxy']} %{round(x['error_rate'] * 100)}" for x in s["proxies"]) or "-"
    statuses = ", ".join(f"{k}: {v}" for k, v in sorted(s["statuses"].items())) or "-"
    return "\n".join([
        f"Özet: {s['job']} ({s['duration_s']} sn)",
        f"Başarılı sayfa: {p['ok']}",
        f"Başarısız sayfa: {p['failed']}",
        f"Atlanan sayfa: {sum(p['skipped'].values())}",
        f"Yazılan satır: {i['written']}",
        f"Tekrar (atlandı): {i['duplicate']}",
        f"Durum kodları: {statuses}",
        f"Engel / CAPTCHA / Cloudflare: {s['blocked']} / {s['captcha']} / {s['cloudflare']}",
        f"Yeniden deneme / motor yükseltme: {s['retries']} / {s['escalations']}",
        f"Sayfa süresi ort/p50/p95: {pt['avg']:.2f} / {pt['p50']:.2f} / {pt['p95']:.2f}",
        f"Proxy hata oranı: {proxies}",
    ])
