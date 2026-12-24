"""Проверка работающего serve только на изолированной установке."""

import os
import time
from uuid import uuid4

import httpx

if os.getenv("MUNINN_PORT") != "8185":
    raise SystemExit("Используйте тестовый профиль")
with httpx.Client(
    base_url="http://127.0.0.1:8185/api/v1/", trust_env=False, timeout=20
) as client:
    start = time.monotonic()
    card = (
        client.post(
            "spaces/personal/items",
            headers={"Idempotency-Key": uuid4().hex},
            json={"text": "Как сохранить урожай яблок. Сушите ломтики на решётке."},
        )
        .raise_for_status()
        .json()
    )
    path = "items/" + card["id"]
    try:
        for _ in range(150):
            row = client.get(path).raise_for_status().json()
            if row["state"] not in ("queued", "running"):
                break
            time.sleep(1)
        print(row["last_job"], "elapsed", time.monotonic() - start)
        assert row["state"] == "ready" and row["analysis"]["model"] == "gpt-6-luna"
    finally:
        client.delete(path).raise_for_status()
