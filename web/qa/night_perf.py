import ctypes
import json
import math
import statistics
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import quote

import httpx

assert sys.platform == "win32"


def memory():
    buf = (ctypes.c_ulonglong * 8)()
    buf[0] = 64
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(buf))
    return {"free_mib": buf[2] // 2**20, "commit_free_mib": buf[4] // 2**20}


name = sys.argv[1]
n = int(sys.argv[2])
out = Path("docs/night") / f"{name}-{n}.json"
out.parent.mkdir(exist_ok=True, parents=True)
report = {"size": n, "mode": name, "memory": memory(), "tests": {}}


def save():
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf8")


with httpx.Client(
    base_url="http://127.0.0.1:8185/api/v1/", timeout=5, trust_env=False
) as c:
    report["health"] = c.get("health").raise_for_status().json()
    path = "spaces/personal/items"
    for kind in ["page", "search", "save"]:
        rec = report["tests"][kind] = {"warm": [], "timeouts": 0, "timing": []}
        for j in range(31):
            if memory()["free_mib"] < 160:
                report["pressure"] = memory()
                save()
                raise SystemExit(4)
            t = time.perf_counter()
            try:
                if kind == "save":
                    r = c.post(
                        path + "?provider=manual",
                        headers={"Idempotency-Key": uuid.uuid4().hex},
                        json={"text": "Синтетический контроль записи"},
                    )
                else:
                    url = path + (
                        "?q=" + quote("маркер" + str((j * 7) % n + 1) + "х")
                        if kind == "search"
                        else ""
                    )
                    r = c.get(url)
                ms = round((time.perf_counter() - t) * 1000, 2)
                r.raise_for_status()
                if kind == "save":
                    c.delete("items/" + r.json()["id"]).raise_for_status()
                else:
                    assert r.json()["total"] > 0
                rec["bytes"] = len(r.content)
                if r.headers.get("Server-Timing"):
                    rec["timing"].append(r.headers["server-timing"])
                if j:
                    rec["warm"].append(ms)
                else:
                    rec["cold"] = ms
                if ms > 3000:
                    report["pressure"] = memory()
                    save()
                    raise SystemExit(5)
            except httpx.TimeoutException:
                rec["timeouts"] += 1
                save()
                raise SystemExit(6)
        rec["p50"] = statistics.median(rec["warm"])
        rec["p95"] = sorted(rec["warm"])[math.ceil(0.95 * len(rec["warm"])) - 1]
        print(kind, rec["cold"], rec["p50"], rec["p95"], rec["bytes"])
        report["end_memory"] = memory()
        save()
