# Spike (throwaway): long browser crawl memory on this OS, using the real framework (main) via its CLI.
# Runs the books example job with engine=browser through N pages and samples the process tree's memory.
import json, subprocess, sys, tempfile, time
from pathlib import Path
import psutil, yaml

app, label, pages, recycle = Path(sys.argv[1]).resolve(), sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
job = yaml.safe_load((app / "jobs/example_job.yaml").read_text(encoding="utf-8"))
job.update(name=label, engine="browser")
job["browser"]["recycle_after"] = recycle
work = Path(tempfile.mkdtemp())
(work / "job.yaml").write_text(yaml.safe_dump(job), encoding="utf-8")

def tree_mem(p):
    procs = [p] + p.children(recursive=True)
    rss = uss = 0; n = 0
    for q in procs:
        try:
            rss += q.memory_info().rss; n += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        try:
            uss += q.memory_full_info().uss
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            uss = float("nan")  # macOS needs root for children's USS; Windows/Linux allow it
    return rss, uss, n, p.memory_info().rss

t0 = time.time()
proc = subprocess.Popen([sys.executable, "-m", "scraper", "run", "job.yaml", "--fresh",
                         "--max-pages", str(pages), "--log-level", "WARNING"], cwd=work,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
ps = psutil.Process(proc.pid); samples = []
while proc.poll() is None:
    try:
        samples.append((time.time() - t0, *tree_mem(ps)))
    except psutil.NoSuchProcess:
        break
    time.sleep(3)
out = proc.stdout.read().decode("utf-8", "replace")
summ = next(work.glob("output/*_summary.json"), None)
s = json.loads(summ.read_text(encoding="utf-8")) if summ else {}
MB = 1 / 2**20
peak_uss = max((x[2] for x in samples if x[2] == x[2]), default=float('nan')) * MB; peak_rss = max(x[1] for x in samples) * MB
peak_py = max(x[4] for x in samples) * MB
# memory at each tenth of the run (time-based), unique-set-size sum of the whole tree
at = lambda i, k: samples[min(len(samples) - 1, int(len(samples) * k / 10))][i] * MB
series_uss = [round(at(2, k)) if at(2, k) == at(2, k) else None for k in range(1, 11)]
series_rss = [round(at(1, k)) for k in range(1, 11)]
msg = (f"{label} os={sys.platform} exit={proc.returncode} pages_ok={s.get('pages', {}).get('ok')} failed={s.get('pages', {}).get('failed')} "
       f"rows={s.get('items', {}).get('written')} secs={round(time.time() - t0)} recycle_after={recycle} "
       f"peak_tree_uss_mb={peak_uss:.0f} peak_tree_rss_mb={peak_rss:.0f} peak_python_rss_mb={peak_py:.0f} "
       f"max_procs={max(x[3] for x in samples)} uss_by_tenth_mb={series_uss} rss_by_tenth_mb={series_rss}")
print(msg)
print(f"::notice title=mem-{label}::{msg}")
if proc.returncode != 0:
    tail = " | ".join(out.strip().splitlines()[-6:]).replace("%", "%25")
    print(f"::error title=mem-{label}-output::{tail[:900]}")
    sys.exit(1)
