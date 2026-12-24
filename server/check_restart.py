"""Приёмочный прогон из корня проекта, только с тестовыми записями."""

import os
import statistics
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import httpx

client = httpx.Client(
    base_url="http://127.0.0.1:"
    + str(int(os.getenv("MUNINN_PORT", "8080")))
    + "/api/v1/",
    timeout=30,
    trust_env=False,
)
created = []


def post(**data):
    res = (
        client.post(
            "spaces/personal/items?duplicate=true",
            headers={"Idempotency-Key": uuid4().hex},
            **data,
        )
        .raise_for_status()
        .json()
    )
    path = "items/" + res["id"]
    created.append(path)
    return path


def ready():
    start = time.monotonic()
    while time.monotonic() - start < 180:
        try:
            if client.get("health").is_success:
                return round(time.monotonic() - start, 2)
        except httpx.HTTPError:
            pass
        time.sleep(1)
    raise RuntimeError("API не запустился")


def main():
    ready()
    data = Path(__file__).with_name("demo").joinpath("salad.png").read_bytes()
    path = post(files={"file": ("test.png", data)})
    item = client.get(path).raise_for_status().json()
    x, y = 1200, 320
    client.patch(
        path + "/placement",
        json={"x": x, "y": y, "version": item["placements"][0]["version"]},
    ).raise_for_status()
    fields = {
        "title": "Пробная запись",
        "kind": "recipe",
        "composition": "complete",
        "ingredients": [{"name": "кукуруза", "role": "included"}],
    }
    client.patch(
        path,
        json={
            "revision": item["revision"],
            "corrections": [{"field_path": k, "value": v} for k, v in fields.items()],
        },
    ).raise_for_status()
    for _ in range(3):
        post(json={"text": "Синтетическая запись " + uuid4().hex})
    subprocess.run(["docker", "compose", "restart", "db"], check=True)
    subprocess.run(["docker", "compose", "restart", "app"], check=True)
    print("Ожидание API, с", ready())
    saved = client.get(path).raise_for_status().json()
    p = saved["placements"][0]
    assert p["pinned"] and (p["x"], p["y"]) == (x, y)
    assert client.get("assets/" + saved["assets"][0]["id"]).content == data
    q = {"q": "с кукурузой без майонеза"}
    assert item["id"] in [
        r["id"] for r in client.get("spaces/personal/items", params=q).json()["items"]
    ]
    endpoint = "spaces/demo/items"
    client.get(endpoint, params=q).raise_for_status()
    timings = []
    for _ in range(25):
        t = time.perf_counter()
        result = client.get(endpoint, params=q).raise_for_status().json()
        timings.append((time.perf_counter() - t) * 1000)
    print(
        "Демо",
        result["total"],
        "медиана, мс",
        round(statistics.median(timings), 1),
        "p95, мс",
        round(sorted(timings)[23], 1),
    )


if __name__ == "__main__":
    if (
        os.getenv("MUNINN_PORT") != "8185"
        or os.getenv("COMPOSE_PROJECT_NAME") != "muninn15check"
        or client.get("health").json()["profile"] != "manual"
    ):
        raise SystemExit("Требуется изолированная установка в ручном режиме")
    try:
        main()
    finally:
        for path in created:
            client.delete(path).raise_for_status()
        print("Удалено тестовых записей", len(created))
