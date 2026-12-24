"""Приёмка новой очереди через настоящий обработчик. Только QA на loopback."""

import json
import sys
import time
import uuid
from pathlib import Path

import httpx

art = Path("docs/night/cloud.json")
data = json.loads(art.read_text(encoding="utf-8")) if art.exists() else {}


def save():
    art.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def watch(c, i, stop):
    for _ in range(90):
        row = c.get("items/" + i).raise_for_status().json()
        if row["state"] in stop and not row["preparing"]:
            return row
        time.sleep(2)
    raise RuntimeError("deadline")


with httpx.Client(
    base_url="http://127.0.0.1:8185/api/v1/", timeout=18, trust_env=False
) as c:
    h = c.get("health").raise_for_status().json()
    assert h["profile"] == "local_codex"
    if sys.argv[1] == "prepare":
        assert h["worker"] == "offline"
        data = {"lost": {"id": Path(".runtime/lost").read_text()}}
        for name, path in (
            ("image", ".runtime/night.png"),
            ("video", ".runtime/night.mp4"),
        ):
            key = uuid.uuid4().hex
            content = Path(path).read_bytes()
            start = time.monotonic()
            res = (
                c.post(
                    "spaces/personal/items",
                    files={"file": (name, content)},
                    headers={"Idempotency-Key": key},
                )
                .raise_for_status()
                .json()
            )
            data[name] = {
                "id": res["id"],
                "save_ms": round((time.monotonic() - start) * 1000, 1),
            }
            save()
            second = (
                c.post(
                    "spaces/personal/items",
                    files={"file": (name, content)},
                    headers={"Idempotency-Key": key},
                )
                .raise_for_status()
                .json()
            )
            assert second["id"] == res["id"]
            original = c.get("items/" + res["id"]).json()["assets"][0]
            assert c.get("assets/" + original["id"]).content == content
            row = watch(c, res["id"], {"failed", "queued"})
            print(name, row["state"], row["origin_info"])
            assert row["state"] == "queued"
            if name == "video":
                assert row["origin_info"]["speech"] == "recognized"
                data[name]["frames"] = row["origin_info"]["frames"]
            save()
    else:
        for name, entry in data.items():
            row = watch(c, entry["id"], {"ready", "failed", "paused"})
            entry.update(
                state=row["state"],
                job=row["last_job"],
                kind=row["kind"],
                evidence=len(row["fields"].get("evidence", [])),
            )
            print(name, entry)
            save()
            assert (
                row["state"] == "ready" and row["analysis"]["provider"] == "local_codex"
            )
            if name == "lost":
                assert row["last_job"]["attempts"] >= 2
            if name == "image":
                assert any(
                    i["amount_text"] and "175" in i["amount_text"]
                    for i in row["fields"]["ingredients"]
                )
