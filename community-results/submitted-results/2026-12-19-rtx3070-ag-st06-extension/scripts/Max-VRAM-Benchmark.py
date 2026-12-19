"""Standalone AG-ST06 G/H runner. No network downloads or agent processes."""
from pathlib import Path
import os, sys, json, re, time, socket, subprocess, datetime, urllib.request, ctypes

ROOT = Path(os.environ["BASALTERE_ROOT"])
BENCH = Path(os.environ["BASALTERE_BENCH_ROOT"])
RUNTIME = ROOT / "runtime/v2.0/basaltere-v2.0-win64-sm86"
PYTHON = ROOT / "shared/python/ab720f606653b6ee/Scripts/python.exe"
ENGINE = RUNTIME / "bin/basalt.exe"
REPO = ROOT / "benchmarks/Jesse-Expert-Profile/repo"
FIXTURE = ROOT / "benchmarks/Jesse-Expert-Profile/work/extended-context-16gb"
SOURCE = ROOT / "logs/jesse-reserve256-20261219-222553"
SCRIPT = REPO / "research/scripts/AG-ST06.py"
MODEL = ROOT / "models/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-DFlash2.basalt"
PROFILE = ROOT / "profiles/gsq-spec8-trained-16gb-v1.prof"

def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def save(path, data):
    path.write_bytes((json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))

def ram():
    class State(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (name, ctypes.c_ulonglong) for name in
            ("total_phys", "avail_phys", "total_page", "avail_page", "total_virtual", "avail_virtual", "extended")]
    s = State()
    s.length = ctypes.sizeof(s)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
        raise RuntimeError("RAM measurement failed")
    return {"total_mib": s.total_phys // 1048576, "available_mib": s.avail_phys // 1048576, "load_pct": s.load}

def gpu(env):
    p = subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version,memory.total,memory.used,memory.free,pstate,pcie.link.gen.current,pcie.link.width.current",
                        "--format=csv"], capture_output=True, text=True, env=env, check=True)
    return p.stdout

def port_open():
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", 8080)) == 0

def stop_owned(proc):
    if proc is not None and proc.poll() is None:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        proc.wait(timeout=60)

def validate():
    if os.name != "nt":
        raise RuntimeError("Windows is required")
    for p in (PYTHON, ENGINE, SCRIPT, MODEL, PROFILE, FIXTURE):
        if not p.exists():
            raise RuntimeError("Missing prerequisite: " + str(p))
    configs = {v: read_json(SOURCE / v / "server-config.json") for v in "EF"}
    for v, c in configs.items():
        m = c["models"][0]
        if (Path(m["model"]) != MODEL or m["vram-reserve-mib"] != 256 or
            m["max-context"] != 262144 or m["spec"] != 8 or m["kv"] != "nvfp4" or
            m["prefill"] != 8192 or c["engine"]["adapt-every"] != 1):
            raise RuntimeError("Unexpected saved E/F configuration: " + v)
    if configs["E"]["engine"].get("expert-profile") or Path(configs["F"]["engine"]["expert-profile"]) != PROFILE:
        raise RuntimeError("Unexpected profile configuration")
    return {"G": configs["E"], "H": configs["F"]}

def summarize(run, log, native):
    folder = next((run / "agent-endurance").glob("AG-ST06-*"), None)
    if not folder or not (folder / "summary.json").exists():
        return {"error": "No benchmark summary", "complete": False}
    sm = read_json(folder / "summary.json")
    pn = pm = 0
    with (folder / "calls.jsonl").open(encoding="utf-8-sig") as f:
        for line in f:
            t = json.loads(line).get("timings", {})
            pn += t.get("prompt_n", 0)
            pm += t.get("prompt_ms", 0)
    hits = lookups = 0
    slots = resident = probe = None
    capacity, swaps = [], []
    if native and native.exists():
        with native.open(encoding="utf-8-sig", errors="replace") as f:
            for line in f:
                m = re.search(r"decode expert cache hit rate: [\d.]+% \((\d+) hits / (\d+) lookups\)", line)
                if m: hits += int(m[1]); lookups += int(m[2])
                m = re.search(r"pre-filled (\d+) of (\d+) slots from the profile \((\d+) MB", line)
                if m: slots = {"filled": int(m[1]), "capacity": int(m[2]), "profile_prefill_MB": int(m[3])}
                m = re.search(r"resident RAM mode: ([\d.]+) GiB.*adaptive swaps (on|off)", line)
                if m: resident = {"pinned_experts_GiB": float(m[1]), "adaptive": m[2]}
                m = re.search(r"PCIe probe: ([\d.]+) GB/s", line)
                if m: probe = float(m[1])
                m = re.search(r"expert cache (\d+) -> (\d+) slots", line)
                if m: capacity.append([int(m[1]), int(m[2])])
                m = re.search(r"window (\d+): (\d+) swaps in (\d+) rounds", line)
                if m: swaps.append(list(map(int, m.groups())))
    stdout = (log / "server.stdout.log").read_text(encoding="utf-8-sig", errors="replace")
    m = re.search(r"\[server\] loaded\s+[\d.]+GiB ([\d.]+)s", stdout)
    tt = re.search(r"ttft=([\d.]+)s", stdout)
    return {"benchmark": sm, "complete": sm.get("stop_reason") == "Task limit",
            "tasks_per_min": 60 * sm["passed_tasks"] / sm["elapsed_seconds"] if sm.get("elapsed_seconds") else None,
            "prefill_tokens": pn, "prefill_ms": pm, "prefill_tps": 1000 * pn / pm if pm else None,
            "decode_hits": hits, "decode_lookups": lookups, "decode_misses": lookups - hits,
            "decode_hit_pct": 100 * hits / lookups if lookups else None,
            "initial_slots": slots, "resident": resident, "capacity_events": capacity,
            "logged_swap_windows": swaps, "pcie_probe_GBs": probe,
            "model_load_s": float(m[1]) if m else None, "first_ttft_s": float(tt[1]) if tt else None,
            "run_dir": str(run), "native_log": str(native) if native else None}

def run_one(label, cfg, out, logs, base_env):
    if port_open():
        raise RuntimeError("Port 8080 is already in use; no process was stopped")
    run, log = out / label, logs / label
    run.mkdir(); log.mkdir()
    for sub in ("home", "local", "roaming", "cuda-cache"):
        (log / sub).mkdir()
    env = base_env.copy()
    env.update(HOME=str(log / "home"), USERPROFILE=str(log / "home"),
               LOCALAPPDATA=str(log / "local"), APPDATA=str(log / "roaming"),
               XDG_CACHE_HOME=str(log / "cache"), CUDA_CACHE_PATH=str(log / "cuda-cache"),
               BENCHMARK_ROOT=str(run))
    save(log / "server-config.json", cfg)
    subprocess.run(["cmd", "/c", "mklink", "/J", str(run / "extended-context-16gb"), str(FIXTURE)],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, check=True)
    def snapshot(tag):
        (log / ("gpu-" + tag + ".csv")).write_text(gpu(env), encoding="utf-8")
        save(log / ("ram-" + tag + ".json"), ram())
    snapshot("before")
    print(f"{label}: starting engine", flush=True)
    server = bench = native = None
    with (log / "server.stdout.log").open("wb") as so, (log / "server.stderr.log").open("wb") as se:
        try:
            server = subprocess.Popen([str(ENGINE), "serve", "--config", str(log / "server-config.json")],
                                      cwd=log, env=env, stdout=so, stderr=se)
            deadline = time.monotonic() + 1800
            while time.monotonic() < deadline:
                if server.poll() is not None:
                    raise RuntimeError(f"{label}: engine exited before readiness")
                try:
                    with urllib.request.urlopen("http://127.0.0.1:8080/v1/models", timeout=3) as f:
                        models = json.load(f)["data"]
                    if any(m.get("id") == "qwen4" and m.get("context_length") == 262144 and
                           m.get("status", {}).get("value") == "loaded" for m in models):
                        break
                except (OSError, ValueError, KeyError):
                    pass
                time.sleep(2)
            else:
                raise RuntimeError(f"{label}: engine readiness timed out")
            text = (log / "server.stdout.log").read_text(encoding="utf-8-sig", errors="replace")
            match = re.search(r"(?m)^\[server\] engine log:\s*(.+?)\r?$", text)
            if not match:
                raise RuntimeError(f"{label}: native log path missing")
            native = Path(match[1].strip())
            if not native.exists() or not native.resolve().is_relative_to(ROOT.resolve()):
                raise RuntimeError(f"{label}: native log is not on F: under Basaltere")
            native_text = native.read_text(encoding="utf-8-sig", errors="replace")
            expected = "qwen4exp-40x256.prof" if label == "G" else PROFILE.name
            if (expected not in native_text or "adaptive swaps on" not in native_text or
                not re.search(r"pre-filled \d+ of \d+ slots from the profile", native_text)):
                raise RuntimeError(f"{label}: profile or adaptive state not confirmed")
            snapshot("ready")
            print(f"{label}: benchmark running", flush=True)
            with (log / "benchmark-console.log").open("wb") as output:
                bench = subprocess.Popen([str(PYTHON), "-u", str(SCRIPT), "--minutes", "60", "--tasks", "100"],
                                         cwd=REPO, env=env, stdout=output, stderr=subprocess.STDOUT)
                deadline = time.monotonic() + 3600
                next_mark = 10
                with (log / "benchmark-console.log").open("r", encoding="utf-8", errors="replace") as tail:
                    while True:
                        for line in tail:
                            m = re.search(r"\b(?:PASS|FAIL)\s*\|.*?(\d+)/(\d+)\s*\|", line)
                            if m and int(m[2]) >= next_mark:
                                print(f"{label}: {m[1]}/{m[2]} passed", flush=True)
                                next_mark = (int(m[2]) // 10 + 1) * 10
                        if bench.poll() is not None:
                            break
                        if time.monotonic() >= deadline:
                            stop_owned(bench)
                            save(log / "benchmark-exit.json", {"timeout": True, "exit_code": bench.returncode})
                            break
                        if server.poll() is not None:
                            stop_owned(bench)
                            raise RuntimeError(f"{label}: engine stopped during benchmark")
                        time.sleep(2)
                if not (log / "benchmark-exit.json").exists():
                    save(log / "benchmark-exit.json", {"timeout": False, "exit_code": bench.returncode})
            snapshot("end")
        finally:
            stop_owned(bench)
            stop_owned(server)
    for _ in range(60):
        if not port_open():
            break
        time.sleep(1)
    else:
        raise RuntimeError("Port still listening after shutdown; no further engine started")
    result = summarize(run, log, native)
    save(out / (label + "-metrics.json"), result)
    print(f"{label}: " + ("completed" if result.get("complete") else "incomplete; partial results preserved"), flush=True)
    return result

def main():
    configs = validate()
    if "--validate-only" in sys.argv:
        print("Validation passed: prerequisites and G/H configuration identities. No benchmark started.")
        return 0
    if len(sys.argv) != 1:
        raise RuntimeError("Unknown argument")
    env = os.environ.copy()
    env.update(TEMP=str(ROOT / "tmp"), TMP=str(ROOT / "tmp"),
               PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
    env["PATH"] = r"" + env["PATH"]
    if port_open():
        raise RuntimeError("Port 8080 is already in use; no process was stopped")
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = BENCH / ("max-vram-" + stamp)
    logs = ROOT / "logs" / ("jesse-max-vram-" + stamp)
    out.mkdir(); logs.mkdir()
    print("Results:", out, flush=True)
    print("Logs:", logs, flush=True)
    results = {}
    try:
        (out / "gpu-before-all.csv").write_text(gpu(env), encoding="utf-8")
        save(out / "ram-before-all.json", ram())
        for label in "GH":
            results[label] = run_one(label, configs[label], out, logs, env)
            save(out / "run-status.json", {v: z.get("complete", False) for v, z in results.items()})
        # Same metrics and units as E/F, with direct E/G, F/H and G/H contrasts.
        previous = ROOT / "logs/jesse-reserve256-20261219-222553"
        for label in "EF":
            old = BENCH / "20261219-194614/reserve256-20261219-222553" / (label + "-metrics.json")
            results[label] = read_json(old)
        contrasts = {}
        for a, b in (("E", "G"), ("F", "H"), ("G", "H")):
            x, y = results[a], results[b]
            fields = {}
            for k in ("elapsed_seconds", "weighted_decode_tps", "generated_tokens", "cache_pct",
                      "draft_acceptance_pct", "minimum_free_ram_mib"):
                u, v = x.get("benchmark", {}).get(k), y.get("benchmark", {}).get(k)
                if u is not None and v is not None:
                    fields[k] = {"from": u, "to": v, "delta": v-u, "percent_of_first": 100*(v-u)/u if u else None}
            for k in ("tasks_per_min", "prefill_tps", "decode_hit_pct", "pcie_probe_GBs", "model_load_s", "first_ttft_s"):
                u, v = x.get(k), y.get(k)
                if u is not None and v is not None:
                    fields[k] = {"from": u, "to": v, "delta": v-u, "percent_of_first": 100*(v-u)/u if u else None}
            u, v = (x.get("initial_slots") or {}).get("capacity"), (y.get("initial_slots") or {}).get("capacity")
            if u and v:
                fields["initial_slots"] = {"from": u, "to": v, "delta": v-u, "percent_of_first": 100*(v-u)/u}
            contrasts[a + "->" + b] = fields
        save(out / "all-metrics.json", results)
        save(out / "comparisons.json", contrasts)
        lines = ["# Maximum available VRAM comparison", "",
                 "| Metric | E | F | G | H |", "|---|---:|---:|---:|---:|"]
        for title, key, source in (
            ("Passed", "passed_tasks", "benchmark"), ("Completed", "completed_tasks", "benchmark"),
            ("Elapsed s", "elapsed_seconds", "benchmark"), ("Decode tokens/s", "weighted_decode_tps", "benchmark"),
            ("Tasks/min", "tasks_per_min", ""), ("Prefill tokens/s", "prefill_tps", ""),
            ("Decode expert hit %", "decode_hit_pct", ""), ("DFlash2 acceptance %", "draft_acceptance_pct", "benchmark"),
            ("Minimum free RAM MiB", "minimum_free_ram_mib", "benchmark"), ("PCIe probe GB/s", "pcie_probe_GBs", "")):
            vals = []
            for v in "EFGH":
                z = results[v].get(source, {}) if source else results[v]
                n = z.get(key)
                vals.append(f"{n:.2f}" if isinstance(n, (float, int)) else "Not available")
            lines.append("| " + title + " | " + " | ".join(vals) + " |")
        lines += ["", "All runs use 256 MiB reserve. E/G use the bundled profile; F/H use the trained profile.",
                  "GPU and RAM snapshots are in the runtime log directory. Actual allocation and desktop usage may vary.",
                  "Single observations do not establish causal effects. Absolute and percentage contrasts are in comparisons.json."]
        (out / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        if not all(results[v].get("complete") for v in "GH"):
            print("One or more runs were incomplete. Partial results are preserved.", flush=True)
            return 1
        print("Both benchmarks completed. Results:", out, flush=True)
        return 0
    except BaseException as e:
        save(out / "failure.json", {"error": type(e).__name__, "message": str(e),
                                   "completed_runs": list(results), "logs": str(logs)})
        print("Benchmark stopped. Partial results and logs preserved:", out, flush=True)
        raise

if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("Cancelled. Owned processes were stopped.", flush=True)
        sys.exit(130)
    except Exception as exc:
        print("FAILED:", str(exc), flush=True)
        sys.exit(1)
