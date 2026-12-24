import uuid
from copy import deepcopy
from pathlib import Path

import pytest
from fixtures import Fixture, catalog
from schema import ExtractionV1
from search import canonical, match, parse
from storage import transaction

IMAGE = Path(__file__).resolve().parents[1] / "demo/salad.png"

Q = "с кукурузой без майонеза"
DEMO = "/spaces/demo/items"
HOME = "/spaces/personal/items"


@pytest.mark.parametrize(
    "ix,expected",
    [
        (0, "Точные совпадения"),
        (8, "Состав неполный"),
        (9, None),
        (10, None),
        (11, None),
        (3, "Точные совпадения"),
        (12, "По желанию"),
    ],
)
def test_control(ix, expected):
    conditions, free = parse(Q, {canonical("кукуруза"), canonical("майонез")})
    assert not free
    found = match(catalog[ix][2], conditions)
    assert (found[0] if found else None) == expected


def test_contract():
    for text, data, result in catalog:
        ExtractionV1.model_validate(result).verify(
            {"image-1": None} if data else {"text-1": text}
        )
    for key, value in [
        ("minutes", "15"),
        ("minutes_evidence_id", None),
        ("kind", "note"),
        ("evidence", []),
    ]:
        with pytest.raises(ValueError):
            ExtractionV1.model_validate({**catalog[0][2], key: value}).verify(
                {"image-1": None}
            )
    for key in ["text", "source_id", "id"]:
        obj = deepcopy(catalog[5][2])
        for e in obj["evidence"]:
            e[key] = "missing"
        with pytest.raises(ValueError):
            ExtractionV1.model_validate(obj).verify({"text-1": catalog[5][0]})
    with pytest.raises(ValueError):
        Fixture().extract({"text-1": "Неизвестный материал"}, {}, None)


def test_search(client):
    def find(q):
        return client.get(DEMO, params={"q": q}).json()

    assert find("")["total"] == 30
    assert {k: len(v) for k, v in find(Q)["buckets"].items()} == {
        "Точные совпадения": 2,
        "Состав неполный": 1,
        "По желанию": 1,
    }
    assert find(Q + " до 11 минут")["total"] == 1
    assert find("Салат без майонеза")["items"][0]["title"] == "Салат без майонеза"
    assert find("кукурузззой")["total"] == 0
    assert find("Ротация логов")["items"][0]["title"] == "Ротация логов"
    assert find("кукурузной муки")["total"] == 1
    assert client.get(DEMO, params={"limit": 2}).json()["next_cursor"] == 2
    assert client.get(HOME, params={"q": Q}).json()["total"] == 0
    assert (
        client.get("/spaces/demo/map?bounds=-5000,-5000,5000,5000&zoom=1").status_code
        == 200
    )


def key():
    return {"Idempotency-Key": str(uuid.uuid4())}


def test_link(client):
    i = client.post(
        HOME, json={"url": "https://example.org/recipe"}, headers=key()
    ).json()
    assert i["state"] == "link_only"
    path = "/items/" + i["id"]
    f = {"file": ("a.png", IMAGE.read_bytes())}
    assert client.post(path + "/assets", files=f).json()["state"] == "manual"
    assert client.post(HOME, files=f, headers=key()).status_code == 409
    assert (
        client.post(HOME + "?duplicate=true", files=f, headers=key()).status_code == 201
    )
    assert (
        client.post(HOME, json={"url": "javascript:test"}, headers=key()).status_code
        == 422
    )
    assert (
        client.post(HOME + "?provider=fixture", files=f, headers=key()).status_code
        == 422
    )
    assert client.post(path + "/retry?provider=local_codex").status_code == 422
    assert client.delete(path).status_code == 200


def test_pasted(client):
    from io import BytesIO

    from PIL import Image

    data = BytesIO()
    with Image.open(IMAGE) as im:
        im.convert("RGBA").save(data, "PNG", compress_level=0)
    for payload, state in [
        (data.getvalue(), "ready"),
        (catalog[0][2]["summary"], "ready"),
        ("Другой текст", "failed"),
    ]:
        kwargs = (
            {"json": {"text": payload}}
            if isinstance(payload, str)
            else {"files": {"file": ("a.png", payload)}}
        )
        c = client.post(
            DEMO + "?provider=fixture&duplicate=true", headers=key(), **kwargs
        ).json()
        path = "/items/" + c["id"]
        assert client.get(path).json()["state"] == state
        client.delete(path)


def test_revision(client):
    path = (
        "/items/"
        + client.post(
            DEMO + "?provider=fixture&duplicate=true",
            files={"file": ("a.png", IMAGE.read_bytes())},
            headers=key(),
        ).json()["id"]
    )
    card = client.get(path).json()
    assert card["state"] == "ready"
    pos = card["placements"][0]
    target = {"x": 155, "y": 623, "version": pos["version"]}
    assert client.patch(path + "/placement", json=target).is_success
    assert client.patch(path + "/placement", json=target).status_code == 409
    edit = {
        "revision": card["revision"],
        "corrections": [
            {
                "field_path": "ingredients",
                "value": [{"name": "горох", "role": "included"}],
            },
            {"field_path": "collections", "value": ["Планы"]},
        ],
    }
    assert client.patch(path, json=edit).status_code == 200
    assert client.patch(path, json=edit).status_code == 409
    client.post(path + "/retry")
    card = client.get(path).json()
    assert card["fields"]["ingredients"][0]["name"] == "горох"
    assert len(card["placements"]) == 2 and card["placements"][0]["x"] == 155
    assert client.get(DEMO, params={"q": "с горохом"}).json()["total"] == 1
    assert client.get(DEMO, params={"q": Q}).json()["total"] == 4
    client.delete(path)
    assert client.get(DEMO, params={"q": "с горохом"}).json()["total"] == 0


def test_worker(client, monkeypatch):
    secret = uuid.uuid4().hex
    monkeypatch.setenv("WORKER_SECRET", secret)
    path = (
        "/items/"
        + client.post(
            DEMO + "?duplicate=true",
            files={"file": ("a.png", IMAGE.read_bytes())},
            headers=key(),
        ).json()["id"]
    )
    route = path + "/retry?provider=local_codex"

    def call(op, **kwargs):
        return client.post(
            "/worker/" + op, headers={"Authorization": "Bearer " + secret}, json=kwargs
        )

    assert client.post("/worker/claim").status_code == 403
    for result, state in [
        ({"result": "{"}, "failed"),
        ({"error": "quota"}, "paused"),
        ({"error": "timeout"}, "queued"),
    ]:
        assert client.post(route).is_success
        lease = call("claim").json()["lease_id"]
        assert call("renew", lease_id=lease).is_success
        assert call("finish", lease_id=lease, **result).json()["state"] == state
        assert client.get(path).json()["assets"]
    for state in ("queued", "failed"):
        with transaction() as (db, _):
            db.execute(
                "UPDATE jobs SET available_at=now() WHERE item_id=%s",
                (path.split("/")[-1],),
            )
        lease = call("claim").json()["lease_id"]
        assert call("finish", lease_id=lease, error="timeout").json()["state"] == state
    client.post(route)
    lease = call("claim").json()["lease_id"]
    with transaction() as (db, _):
        db.execute("UPDATE jobs SET lease_until=now() WHERE lease_id=%s", (lease,))
    lease2 = call("claim").json()["lease_id"]
    assert call("finish", lease_id=lease, result=catalog[0][2]).status_code == 409
    assert (
        call("finish", lease_id=lease2, result=catalog[0][2]).json()["state"] == "done"
    )
    client.post(route)
    lease = call("claim").json()["lease_id"]
    client.delete(path)
    assert call("finish", lease_id=lease, result=catalog[0][2]).status_code == 409
    assert client.get(path).status_code == 404
