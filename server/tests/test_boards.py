from io import BytesIO
from uuid import uuid4

import access
import av
import media
import numpy as np
import pytest
from fastapi import HTTPException


def key():
    return {"Idempotency-Key": uuid4().hex}


def test_acl(client, monkeypatch):
    s = "/spaces/shared/items"
    personal = client.post(
        "/spaces/personal/items", headers=key(), json={"text": "Только владелец"}
    ).json()
    item = client.post(s, headers=key(), json={"text": "Общая заметка"}).json()
    client.cookies.clear()
    link = client.post("/invites", json={"name": "Гость", "role": "viewer"}).json()
    device = client.get("/invites").json()[0]
    with monkeypatch.context() as m:
        m.setattr(access, "remote", lambda req: True)
        assert client.get(s).status_code == 403
        assert client.post("/join", json=link).is_success
        assert client.post("/join", json=link).status_code == 403
        assert client.get(s).is_success, (
            client.get(s).text,
            client.get("/session").text,
        )
        assert client.get(s).json()["items"][0]["id"] == item["id"]
        assert client.get("/spaces/personal/items").status_code == 403
        assert client.get("/items/" + personal["id"]).status_code == 403
        assert client.delete("/items/" + item["id"]).status_code == 403
        assert client.get("/invites").status_code == 403
        assert client.post("/worker/claim").status_code == 403
    client.delete("/invites/" + device["id"]).raise_for_status()
    with monkeypatch.context() as m:
        m.setattr(access, "remote", lambda req: True)
        assert client.get(s).status_code == 403
    for row in (item, personal):
        client.delete("/items/" + row["id"]).raise_for_status()


def test_url(client, monkeypatch):
    page = media.Text()
    page.feed(
        "<html><script>hidden</script><article>Настоящее описание содержимого с открытой страницы.</article></html>"
    )
    assert "hidden" not in page.result()
    for addr in ["127.0.0.1", "169.254.169.254", "10.0.0.1", "::1", "::ffff:127.0.0.1"]:
        with pytest.raises(HTTPException):
            media.address(addr)
    link = client.post(
        "/spaces/personal/items", headers=key(), json={"url": "https://example.org/a"}
    ).json()
    path = "/items/" + link["id"]
    monkeypatch.setattr(media, "fetch_text", lambda url: page.result())
    assert client.post(path + "/source", json={}).is_success
    assert client.get(path).json()["raw_text"] == page.result()
    assert client.post(path + "/source", json={}).status_code == 409
    assert (
        client.get("/spaces/personal/items", params={"q": "описание"}).json()["total"]
        == 1
    )
    client.delete(path)


def test_clip(client):
    buf = BytesIO()
    with av.open(buf, "w", format="mp4") as clip:
        stream = clip.add_stream("mpeg4", rate=10)
        stream.cctx.width = 320
        stream.cctx.height = 240
        stream.cctx.pix_fmt = "yuv420p"
        for n in range(40):
            frame = av.VideoFrame.from_ndarray(
                np.full((240, 320, 3), n * 6, dtype=np.uint8), format="rgb24"
            )
            for packet in stream.encode(frame):
                clip.mux(packet)
        for packet in stream.encode():
            clip.mux(packet)
    data = buf.getvalue()
    res = client.post(
        "/spaces/personal/items", headers=key(), files={"file": ("a.mp4", data)}
    )
    assert res.status_code == 201, res.text
    path = "/items/" + res.json()["id"]
    files = client.get(path).json()["assets"]
    assert files[0]["mime"] == "video/mp4"
    assert len(files) >= 4 and files[-1]["frame_time"] > 2
    assert client.get("/assets/" + files[0]["id"]).content == data
    assert client.post(path + "/transcribe").status_code in (400, 422, 503)
    assert not client.get(path).json()["raw_text"]
    assert client.post(path + "/source", json={"text": "Текст субтитров"}).is_success
    client.delete(path)
    assert all(client.get("/assets/" + f["id"]).status_code == 404 for f in files)


def test_recover_demo(client):
    import pipeline
    import storage

    with storage.transaction() as (db, _):
        sample = db.execute(
            "SELECT a.* FROM assets a JOIN items i ON i.id=a.item_id WHERE i.space_id='demo' AND i.provider='fixture' LIMIT 1"
        ).fetchone()
    url = "/assets/" + str(sample["id"])
    photo = client.get(url).content
    assert storage.digest(photo) == sample["sha256"]
    (storage.ROOT / (sample["storage_key"] + ".160")).unlink()
    assert client.get(url + "?size=160").content == photo
    storage.BlobStore.remove(sample["storage_key"])
    assert client.get(url).status_code == 410
    pipeline.seed()
    assert client.get(url).content == photo
    assert client.get(url + "?size=160").headers["content-type"] == "image/webp"
