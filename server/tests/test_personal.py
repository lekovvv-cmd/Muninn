import json
import os
import uuid
from pathlib import Path
from statistics import median
from time import perf_counter

import pytest
import vectors
from luna import Analysis
from pydantic import ValidationError
from storage import transaction

home = "/spaces/personal/items"


@pytest.fixture
def local(client, monkeypatch):
    secret = uuid.uuid4().hex
    monkeypatch.setenv("WORKER_SECRET", secret)
    monkeypatch.setenv("MUNINN_PROFILE", "local_codex")

    def worker(op, **body):
        return (
            client.post(
                "/worker/" + op,
                json=body,
                headers={"Authorization": "Bearer " + secret},
            )
            .raise_for_status()
            .json()
        )

    return worker


def upload(client, **kwargs):
    return (
        client.post(
            home + "?duplicate=true",
            headers={"Idempotency-Key": uuid.uuid4().hex},
            **kwargs,
        )
        .raise_for_status()
        .json()
    )


def test_pause(client, local):
    first = upload(client, json={"text": "Сценарий квоты"})
    second = upload(client, json={"text": "Вторая запись"})
    lease = local("claim")["lease_id"]
    assert local("finish", lease_id=lease, error="quota")["state"] == "paused"
    assert local("claim") is None
    path = "/items/" + first["id"]
    client.post(path + "/retry").raise_for_status()
    assert local("claim")["trace"] == second["trace"]
    client.delete(path)
    client.delete("/items/" + second["id"])


def test_invalid_no_fallback(client, local):
    with pytest.raises(ValidationError):
        Analysis.model_validate_json('{"bad":')
    c = upload(client, json={"text": "Просто заметка"})
    job = local("claim")
    assert job["sources"] == {"text-1": "Просто заметка"}
    assert not job["images"]
    assert local("finish", lease_id=job["lease_id"], result="{")["state"] == "failed"
    path = "/items/" + c["id"]
    assert client.get(path).json()["fields"] == {}
    client.delete(path)


@pytest.mark.skipif(
    not os.getenv("CASES"), reason="Generate screenshots with web/qa/generate.mjs"
)
def test_fifty(client, local):
    root = Path(os.environ["CASES"])
    cases = json.loads((root / "cases.json").read_text(encoding="utf-8"))
    assert len(cases) == 50
    ids = []
    ms = []
    for c in cases:
        data = (root / f"{c['i']}.png").read_bytes() if c["png"] else None
        start = perf_counter()
        card = upload(
            client,
            **(
                {"files": {"file": ("anon.png", data)}}
                if data
                else {"json": {"text": c["text"]}}
            ),
        )
        job = local("claim")
        assert card["trace"] == job["trace"] and not job["cached"]
        assert bool(job["images"]) == c["png"]
        path = "/items/" + card["id"]
        ids.append(card["id"])
        org = {
            "primary_group_id": None,
            "proposal_title": c["group"],
            "related_group_ids": [],
        }
        assert (
            local(
                "finish", lease_id=job["lease_id"], result=c["fields"], organization=org
            )["state"]
            == "done"
        )
        ms.append(round((perf_counter() - start) * 1000, 1))
        row = client.get(path).json()
        assert (
            row["fields"] == c["fields"] and row["placements"][0]["title"] == c["group"]
        )
        if data:
            assert client.get("/assets/" + row["assets"][0]["id"]).content == data
        else:
            assert row["raw_text"] == c["text"]
    print("Queue without model (ms)", ms, "median", median(ms))

    def query(q):
        return client.get(home, params={"q": q, "limit": 1}).json()

    assert query("с кукурузой без майонеза")["items"][0]["id"] == ids[0]
    assert query("с кукурузой без майонеза")["total"] == 1
    assert query("с кукурузной мукой")["items"][0]["id"] == ids[4]
    assert query("с горохом без майонеза")["total"] == 0
    assert query("телескоп")["items"][0]["id"] == ids[20]
    assert not vectors.engine
    with transaction() as (db, _):
        assert (
            db.execute(
                "SELECT count(*) n FROM extractions WHERE provider='local_codex'"
            ).fetchone()["n"]
            == 50
        )
    for i in ids:
        client.delete("/items/" + i).raise_for_status()
