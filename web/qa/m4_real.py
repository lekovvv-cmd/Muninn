"""Only the separate QA profile and approved test inputs. Persist metrics, never source text."""

import json
import sys
import time
import uuid
from pathlib import Path

import httpx

art = Path("docs/m4/import.json")
data = json.loads(art.read_text("utf-8")) if art.exists() else {}


def save():
    art.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")


with httpx.Client(
    base_url="http://127.0.0.1:8185/api/v1/", timeout=30, trust_env=False
) as c:
    h = c.get("health").raise_for_status().json()
    assert h["profile"] == "local_codex"
    if sys.argv[1] == "prepare":
        assert (
            h["worker"] == "offline"
            and not data
            and c.get("spaces/personal/items").raise_for_status().json()["total"] == 0
        )
        inputs = [
            ("link" + str(n), {"json": {"url": json.loads(line)["url"]}})
            for n, line in enumerate(
                Path("docs/m4/field.jsonl").read_text("utf-8-sig").splitlines()
            )
            if n < 3
        ]
        inputs += [
            (
                "text1",
                {
                    "json": {
                        "text": "Холодный суп. Нарезать огурцы 380 г, добавить 240 мл кефира. Перемешать и охладить."
                    }
                },
            ),
            (
                "text2",
                {
                    "json": {
                        "text": "Съёмка заката на перевале. Взять штатив и запасные батарейки. Свет меняется каждые пять минут."
                    }
                },
            ),
        ]
        for f in ["night.mp4", "night.png", "test1.png", "test2.png"]:
            inputs.append(
                (f, {"files": {"file": (f, Path(".runtime/m4", f).read_bytes())}})
            )
        for name, options in inputs:
            begin = time.monotonic()
            key = uuid.uuid4().hex
            res = (
                c.post(
                    "spaces/personal/items", headers={"Idempotency-Key": key}, **options
                )
                .raise_for_status()
                .json()
            )
            data[name] = {
                "id": res["id"],
                "ms": round(1000 * (time.monotonic() - begin)),
            }
            save()
            print(name, data[name])
    elif sys.argv[1] == "clear":
        for info in data.values():
            res = c.delete("items/" + info["id"])
            assert res.status_code in (200, 204, 404)
    else:
        for i in range(240):
            done = True
            for name, info in data.items():
                row = c.get("items/" + info["id"]).raise_for_status().json()
                fields = row["fields"]
                details = row.get("origin_info") or {}
                primary = next((x for x in row["placements"] if x["is_primary"]), {})
                info.update(
                    state=row["state"],
                    kind=row["kind"],
                    job=row.get("last_job"),
                    provider=(row.get("analysis") or {}).get("provider"),
                    cover=bool(row.get("cover_id")),
                    origin={
                        k: details[k]
                        for k in (
                            "description",
                            "subtitles",
                            "media",
                            "speech",
                            "poster",
                            "frames",
                            "issue",
                        )
                        if k in details
                    },
                    ingredients=len(fields.get("ingredients", [])),
                    quantities=sum(
                        bool(x.get("amount_text"))
                        for x in fields.get("ingredients", [])
                    ),
                    steps=len(fields.get("steps", [])),
                    evidence=len(fields.get("evidence", [])),
                    composition=fields.get("composition"),
                    group=primary.get("title"),
                )
                if row["preparing"] or (
                    sys.argv[1] != "inspect" and row["state"] in {"queued", "running"}
                ):
                    done = False
            save()
            if done:
                break
            time.sleep(3)
        for key, d in data.items():
            print(
                key,
                d["state"],
                d["kind"],
                d["ingredients"],
                d["steps"],
                d["origin"],
                (d.get("job") or {}).get("error_code"),
            )
