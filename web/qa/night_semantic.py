"""Автономная проверка отложенной загрузки на небольшом стенде."""

import concurrent.futures
import ctypes
import json
import statistics
import sys
import time
from pathlib import Path

import httpx

n = int(sys.argv[1])
assert n in (30, 1000, 10000)


def free():
    mem = (ctypes.c_ulonglong * 8)()
    mem[0] = 64
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem))
    return mem[2] // 2**20


results = {"size": n, "free_mib": [], "timeouts": 0, "warm_ms": []}


def save():
    Path(f"docs/night/model-{n}.json").write_text(json.dumps(results, indent=2))


with httpx.Client(
    base_url="http://127.0.0.1:8185/api/v1/", timeout=90, trust_env=False
) as c:

    def status():
        v = c.get("health", timeout=6).raise_for_status().json()
        assert v["profile"] == "manual"
        return v["vectors"]

    def one(j, semantic=True):
        results["free_mib"].append(free())
        assert results["free_mib"][-1] > 220
        t = time.monotonic()
        try:
            r = c.get(
                "spaces/personal/items",
                params={"q": f"маркер{(j * 7) % n + 1}х", "semantic": semantic},
                timeout=90 if j == 0 else 8,
            ).raise_for_status()
        except httpx.TimeoutException:
            results["timeouts"] += 1
            save()
            raise
        ms = round(1000 * (time.monotonic() - t), 2)
        assert r.json()["total"] and r.json()["items"][0]["title"].endswith(
            f"маркер{(j * 7) % n + 1}х"
        )
        return dict(
            ms=ms,
            bytes=len(r.content),
            count=r.json()["total"],
            timing=r.headers.get("Server-Timing"),
        )

    results["before"] = status()
    if n == 30:
        assert results["before"]["loads"] == 0
    results["lexical"] = one(1, False)
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        future = pool.submit(one, 0)
        time.sleep(0.25)
        results["during"] = status()
        results["while_loading"] = one(2, False)
        results["first"] = future.result()
    save()
    if n == 30:
        results["fill"] = [one(j) for j in (1, 2)]
    results["timing"] = []
    for j in range(1, 31):
        a = one(j)
        results["timing"].append(a)
        results["warm_ms"].append(a["ms"])
        save()
        assert a["ms"] < 3000
    results["after"] = status()
    assert results["after"]["state"] == "ready" and results["after"]["loads"] == 1
    results["p50"] = statistics.median(results["warm_ms"])
    results["p95"] = sorted(results["warm_ms"])[28]
    save()
    print(n, results["first"], results["p50"], results["p95"], results["after"])
