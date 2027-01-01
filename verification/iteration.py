"""Time complete local CLI invocations on the documented 256-function edit."""

from evidence import provenance

import hashlib
import json
from math import ceil
import os
from pathlib import Path
import random
import subprocess
import time

ROOT = Path(__file__).resolve().parent.parent
BINARY = ROOT / ("target/release/pepola.exe" if os.name == "nt" else "target/release/pepola")
LAUNCHER = BINARY if os.name == "nt" else ROOT / "pepola"
CONDITIONS = ("check", "reject", "run", "direct_check")
BASELINE = "1d843e6cb31568047407b7fffa22af749347acdabcd6e826bb7978dfdbef6467"


def graph(seed: int) -> bytes:
    lines = [f"fn f000(x:u32)->u32!{{}}={seed}\n"]
    for i in range(1, 256):
        parent = (i - 1) // 2
        lines.append(f"fn f{i:03}(x:u32)->u32!{{}}=wrap_add(f{parent:03}(x),1)\n")
    return "".join(lines).encode()


def label(data: bytes) -> str:
    state = 14695981039346656037
    for b in data:
        state = (state ^ b) * 1099511628211 % 2**64
    return f"k-{len(data)}-{state:016x}"


def trial(condition: str, seed: int, *, tool=None, version=None):
    src = graph(seed)[:-3] + (b"true" if condition == "reject" else b"2") + b")\n"
    identity = label(src)
    if tool is None:
        tool = BINARY if condition == "direct_check" else LAUNCHER
    args = ["run", "-", "--entry", "f255", "0"] if condition == "run" else ["check", "-"]

    def measure():
        start = time.perf_counter_ns()
        try:
            r = subprocess.run([tool, *args, "--json"], input=src, capture_output=True, timeout=15)
            data = json.loads(r.stdout)
            correct = data.get("source_id") == identity and not r.stderr
            if version is not None:
                correct &= data.get("tool_version") == version
            if condition == "reject":
                correct &= (
                    r.returncode == 1
                    and data.get("ok") is False
                    and data.get("code") == "T001"
                    and data.get("symbol") == "f255"
                    and data.get("path") == [1]
                )
            else:
                correct &= r.returncode == 0 and data.get("ok") is True
                if condition == "run":
                    correct &= data.get("value") == str(9 + seed) and data.get("steps") == 33
                else:
                    correct &= data.get("functions") == 256 and data.get("bytes") == len(src)
            elapsed = time.perf_counter_ns() - start
            return elapsed if correct else None
        except (subprocess.TimeoutExpired, ValueError, OSError):
            return None

    return measure


def percentile(values, p: float):
    rank = ceil(p * len(values))
    ordered = sorted(v for v in values if v is not None)
    return ordered[rank - 1] if rank <= len(ordered) else None


def summary(groups):
    samples = [x for batch in groups for x in batch]
    rng = random.Random(730)
    boot = []
    for _ in range(1000):
        resample = [x for batch in rng.choices(groups, k=len(groups)) for x in batch]
        boot.append(percentile(resample, 0.95))
    return {
        "runs": len(samples),
        "failures": samples.count(None),
        "p50_ns": percentile(samples, 0.50),
        "p95_ns": percentile(samples, 0.95),
        "p99_ns": percentile(samples, 0.99),
        "max_ns": percentile(samples, 1),
        "batch_p95_ns": [percentile(batch, 0.95) for batch in groups],
        "p95_batch_bootstrap_ns": [percentile(boot, 0.025), percentile(boot, 0.975)],
        "samples_ns": groups,
    }


def main():
    baseline = graph(0)
    if len(baseline) != 10990 or hashlib.sha256(baseline).hexdigest() != BASELINE:
        raise SystemExit("Unexpected test fixture")
    setup = subprocess.run(
        [LAUNCHER, "run", "-", "--entry", "f255", "0", "--json"],
        input=baseline,
        check=True,
        capture_output=True,
        timeout=120,
    )
    if json.loads(setup.stdout)["value"] != "8":
        raise SystemExit("Wrong baseline")
    warm = {c: trial(c, 10) for c in CONDITIONS}
    measured = {c: trial(c, 0) for c in CONDITIONS}
    groups = {c: [] for c in CONDITIONS}
    for n in range(20):
        order = CONDITIONS[n % 4 :] + CONDITIONS[: n % 4]
        for c in order:
            for _ in range(10):
                if warm[c]() is None:
                    raise SystemExit(f"Failed warm-up for {c}")
            groups[c].append([measured[c]() for _ in range(50)])
    results = {c: summary(groups[c]) for c in CONDITIONS}
    print(
        json.dumps(
            {**provenance(), "baseline_sha256": BASELINE, "conditions": results},
            separators=(",", ":"),
        )
    )
    if any(v["failures"] for v in results.values()):
        raise SystemExit("A verdict failed. A null measurement counts as infinite latency.")


if __name__ == "__main__":
    main()
