"""Доступность при распознавании речи в ручном профиле, без Chromium и облака."""

import json
import subprocess
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic, sleep

import httpx


def now():
    return monotonic() * 1000


with httpx.Client(
    base_url="http://127.0.0.1:8185/api/v1/", timeout=60, trust_env=False
) as c:
    assert c.get("health").raise_for_status().json()["profile"] == "manual"
    path = "spaces/personal/items"
    assert c.get(path).raise_for_status().json()["total"] == 0
    data = Path(".runtime/night.mp4").read_bytes()
    obj = (
        c.post(
            path,
            files={"file": ("test.mp4", data)},
            headers={"Idempotency-Key": uuid.uuid4().hex},
        )
        .raise_for_status()
        .json()
    )
    item = "items/" + obj["id"]
    try:
        results = []
        for _ in range(2):
            start = now()
            with ThreadPoolExecutor(max_workers=1) as pool:
                f = pool.submit(c.post, item + "/transcribe", timeout=160)
                samples = []
                for idx in range(24):
                    sleep(0.35)
                    if f.done():
                        break
                    tick = now()
                    c.get(path + "?q=тест&semantic=false", timeout=5).raise_for_status()
                    samples.append(round(now() - tick, 2))
                transcript = f.result().raise_for_status().json()["text"]
                assert "салат" in transcript.lower()
                results.append(dict(ms=round(now() - start, 2), lexical=samples))
            assert not c.get(item).raise_for_status().json()["raw_text"]
        assert results[0]["lexical"]
        print("Speech", results)
        results.append(
            {
                "stats": subprocess.check_output(
                    [
                        "docker",
                        "exec",
                        "muninnnight24-app-1",
                        "cat",
                        "/sys/fs/cgroup/memory.peak",
                        "/sys/fs/cgroup/memory.events",
                    ],
                    timeout=8,
                ).decode()
            }
        )
        Path("docs/night/speech.json").write_text(json.dumps(results, indent=2))
    finally:
        c.delete(item).raise_for_status()
