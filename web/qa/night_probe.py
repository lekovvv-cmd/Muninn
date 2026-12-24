"""Сравнение локального сокета контейнера с запросами хоста на том же стенде."""

import http.client
import json
import os
import statistics
import sys
import time
from pathlib import Path
from urllib.parse import quote

assert os.environ.get("NIGHT_QA") == "1" and os.environ.get("PGDATABASE") == "nightqa"
n = int(sys.argv[1])
c = http.client.HTTPConnection("127.0.0.1", 8080, timeout=5)
durations = []
for i in range(31):
    t = time.monotonic()
    c.request(
        "GET",
        "/api/v1/spaces/personal/items?semantic=false&q="
        + quote(f"маркер{i * 7 % n + 1}х"),
    )
    r = c.getresponse()
    content = r.read()
    durations.append(round(1000 * (time.monotonic() - t), 2))
    assert r.status == 200 and json.loads(content)["total"] == 1
c.close()
print(
    json.dumps(
        dict(
            samples=durations,
            first=durations[0],
            p50=statistics.median(durations[1:]),
            p95=sorted(durations[1:])[28],
            cgroup={
                f: Path("/sys/fs/cgroup", f).read_text()
                for f in (
                    "memory.current",
                    "memory.peak",
                    "memory.events",
                    "memory.swap.current",
                    "io.stat",
                    "cpu.stat",
                )
            },
            processes=[
                {
                    k: v
                    for k, v in (
                        line.split(":", 1) for line in p.read_text().splitlines()
                    )
                    if k in ("Name", "VmRSS", "VmPeak", "VmSwap", "Threads")
                }
                for p in Path("/proc").glob("[0-9]*/status")
                if p.exists()
            ],
        )
    )
)
