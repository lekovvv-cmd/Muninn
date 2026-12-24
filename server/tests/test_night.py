import os
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import av
import ingest
import media
import pytest
import vectors
from PIL import Image, ImageDraw
from storage import transaction


def key():
    return {"Idempotency-Key": uuid4().hex}


def test_preparation(client, monkeypatch):
    monkeypatch.setenv("MUNINN_PROFILE", "local_codex")
    url = "https://example.org/article"

    def page(url, info):
        info["description"] = True
        return "Запись о путешествии и путешественниках. Поезд в Самару."

    monkeypatch.setattr(media, "fetch_text", page)
    client.put("/preferences", json={"automatic": False}).raise_for_status()
    path = "/spaces/personal/items"
    a = client.post(path, json={"url": url}, headers=key()).json()
    assert a["state"] == "link_only" and not a["preparing"]
    client.put("/preferences", json={"automatic": True}).raise_for_status()
    headers = key()
    b = client.post(path, json={"url": url}, headers=headers).json()
    assert b["preparing"] and b["state"] == "queued"
    assert ingest.prepare()
    assert client.post(path, json={"url": url}, headers=headers).json()["id"] == b["id"]
    row = client.get("/items/" + b["id"]).json()
    assert row["origin_info"]["description"] and "Самару" in row["raw_text"]
    assert (
        client.get(
            path,
            params={
                "q": "источник:example.org автор:Владелец от:2000-01-01 до:2099-12-31 Самару"
            },
        ).json()["total"]
        == 1
    )
    assert client.get(path, params={"q": "источник:видео"}).json()["total"] == 0
    assert (
        client.get(
            "/spaces/demo/items", params={"q": "с кукурузой без майнеза"}
        ).json()["total"]
        == 4
    )
    for card in (a, b):
        client.delete("/items/" + card["id"]).raise_for_status()


def test_filtered_paging(client):
    url = "/spaces/demo/items"
    params = {"q": "с кукурузой без майонеза", "limit": 2}
    pages = [
        client.get(url, params={**params, "cursor": offset}).json()
        for offset in (0, 2, 4)
    ]
    assert sum(pages[0]["group_matches"].values()) == 4
    assert [r["total"] for r in pages] == [4, 4, 4]
    assert len({c["id"] for r in pages for c in r["items"]}) == 4
    assert not pages[-1]["items"]


def clip(number, voice):
    buf = BytesIO()
    webm = number % 4 == 3
    with av.open(buf, "w", format="webm" if webm else "mp4") as c:
        v = c.add_stream("libvpx" if webm else "mpeg4", rate=10)
        v.cctx.width = 320
        v.cctx.height = 192
        v.cctx.pix_fmt = "yuv420p"
        v.cctx.thread_count = 1
        if voice:
            a = c.add_stream("aac", rate=44100)
            a.cctx.layout = "mono"
        for k in range(70 if voice else 20):
            bg = ("#f9f2cb" if k < 13 else "#bdedd9") if number % 5 else "#ffffff"
            img = Image.new("RGB", (320, 192), bg)
            draw = ImageDraw.Draw(img)
            draw.text(
                (10, 20),
                f"QA {number} / "
                + ("Field notes" if number % 3 == 0 else "Corn with greens"),
                fill="black",
                font_size=21,
            )
            if k in (6, 7):
                draw.rectangle((0, 98, 319, 166), fill="#3e4766")
                draw.text(
                    (12, 110),
                    "New scene"
                    if number % 3 == 0
                    else ("Corn" if number % 2 else "Corn 135 g"),
                    fill="white",
                    font_size=23,
                )
            frame = av.VideoFrame.from_image(img)
            for pkt in v.encode(frame):
                c.mux(pkt)
        for pkt in v.encode():
            c.mux(pkt)
        if voice:
            with av.open(str(voice)) as w:
                for frame in w.decode(audio=0):
                    for pkt in a.encode(frame):
                        c.mux(pkt)
            for pkt in a.encode():
                c.mux(pkt)
    return buf.getvalue()


@pytest.mark.skipif(
    not os.getenv("CASES") or not os.getenv("NIGHT_CLUSTER"),
    reason="Нужен изолированный стенд",
)
def test_hundred(client, monkeypatch):
    root = Path(os.environ["CASES"])
    with transaction() as (db, _):
        assert db.execute(
            "select system_identifier::text as id,current_database() as name from pg_control_system()"
        ).fetchone() == {"id": os.environ["NIGHT_CLUSTER"], "name": "nightqa"}
    monkeypatch.setenv("MUNINN_PROFILE", "local_codex")
    path = "/spaces/personal/items"
    ids = []
    for n in range(100):
        if n < 30:
            data = clip(n, root / "voice.wav" if n == 1 else None)
            headers = key()
            res = client.post(path, files={"file": ("test", data)}, headers=headers)
            assert res.status_code == 201, (n, res.text)
            row = res.json()
            assert row["preparing"]
            detail = "/items/" + row["id"]
            original = client.get(detail).json()["assets"]
            assert (
                len(original) == 1
                and client.get("/assets/" + original[0]["id"]).content == data
            )
            assert ingest.prepare()
            ready = client.get(detail).json()
            assert ready["state"] == "queued" and not ready["preparing"], ready[
                "origin_info"
            ]
            samples = ready["assets"][1:]
            assert 2 <= len(samples) <= 5
            assert any(0.55 <= x["frame_time"] <= 0.81 for x in samples)
            if n == 1:
                assert "салат" in ready["raw_text"].lower()
            else:
                assert not ready["raw_text"]
        elif n < 50:
            res = client.post(
                path,
                files={
                    "file": ("shot.png", (root / f"{(n - 30) * 2}.png").read_bytes())
                },
                headers=key(),
            )
        elif n < 70:
            res = client.post(
                path, json={"url": f"https://127.0.0.1/closed{n}"}, headers=key()
            )
            assert ingest.prepare()
            assert (
                client.get("/items/" + res.json()["id"]).json()["state"] == "link_only"
            )
        else:
            res = client.post(
                path,
                json={
                    "text": f"Наблюдения на маршруте {n}. Запись из полевого дневника."
                },
                headers=key(),
            )
        res.raise_for_status()
        ids.append(res.json()["id"])
    assert len(set(ids)) == 100
    with transaction() as (db, _):
        assert (
            db.execute(
                "SELECT count(*) n FROM jobs WHERE item_id=ANY(%s::uuid[])", (ids,)
            ).fetchone()["n"]
            == 80
        )
    print(
        "100 unique inputs, 30 clips, 20 images, 20 inaccessible URLs, 30 notes, 80 unique jobs, 0 cloud calls"
    )
    for i in ids:
        client.delete("/items/" + i).raise_for_status()
    vectors.stop()


def test_topic_tree(client):
    from layout import group, place
    from pipeline import subtopic

    ids = []
    with transaction() as (db, _):
        root = group(db, "personal", "Краеведение")
        topics = ["Краеведение", "Маяки"]
        for k in range(4):
            i = uuid4()
            ids.append(i)
            db.execute(
                "INSERT INTO items(id,space_id,title,state,provider,fields) VALUES(%s,'personal','Башня','ready','manual',jsonb_build_object('topics',%s::text[]))",
                (i, topics),
            )
            place(db, "personal", i, root, manual=k == 0)
            subtopic(db, "personal", i, topics)
            if k < 3:
                assert not db.execute(
                    "SELECT id FROM groups WHERE parent_id=%s", (root["id"],)
                ).fetchone()
        child = db.execute(
            "SELECT * FROM groups WHERE parent_id=%s", (root["id"],)
        ).fetchone()
    path = "/spaces/personal/"

    def count(g):
        return client.get(path + "items", params={"group": str(g["id"])}).json()[
            "total"
        ]

    assert count(child) == 3 and count(root) == 4

    def patch(g, title, parent=None):
        return client.patch(
            path + "groups/" + str(g["id"]),
            json={
                "title": title,
                "parent": parent,
                "pinned": True,
                "version": g["version"],
            },
        )

    assert patch(root, "Цикл", str(child["id"])).status_code == 422
    patch(child, "Старые маяки").raise_for_status()
    assert count(root) == 1
    assert patch(child, "Устарело").status_code == 409
    undo = path + "groups/" + str(child["id"]) + "/undo"
    client.post(undo).raise_for_status()
    assert count(root) == 4
    with transaction() as (db, _):
        actual = db.execute(
            "SELECT * FROM groups WHERE id=%s", (child["id"],)
        ).fetchone()
        assert actual["title"] == "Маяки" and not actual["pinned"]
    client.post(undo).raise_for_status()
    assert count(root) == 1 and count(child) == 3
    with transaction() as (db, _):
        db.execute("DELETE FROM items WHERE id=ANY(%s)", (ids,))
        db.execute("DELETE FROM grouping_history WHERE group_id=%s", (child["id"],))
        db.execute("DELETE FROM groups WHERE id=ANY(%s)", ([root["id"], child["id"]],))


def test_voice_reuses_model(monkeypatch):
    import sys
    from types import SimpleNamespace

    import speech

    starts = []

    def constructor(*args, **kwargs):
        starts.append(kwargs)
        return SimpleNamespace(transcribe=lambda *a, **k: ([], None))

    monkeypatch.setitem(
        sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=constructor)
    )
    monkeypatch.setattr(speech, "decode", lambda data: data)
    try:
        speech.transcribe(b"one")
        speech.transcribe(b"two")
        assert len(starts) == 1 and starts[0]["cpu_threads"] == 1
    finally:
        speech.speech_model.cache_clear()


def test_ranked_paging_and_edit(client, monkeypatch):
    from layout import group, place

    path = "/spaces/personal/items"
    ids = []
    with transaction() as (db, _):
        folder = group(db, "personal", "Подборка экспедиций")
        for k in range(5):
            i = uuid4()
            ids.append(i)
            db.execute(
                "INSERT INTO items(id,space_id,title,state,provider,embedding) VALUES(%s,'personal',%s,'manual','manual',%s)",
                (i, "облако" if k == 0 else "скалы", [1.0, 0.0]),
            )
            place(db, "personal", i, folder)
    monkeypatch.setattr(vectors, "engine", lambda text: [1.0, 0.0])

    def collect(cursor):
        r = client.get(
            path,
            params={
                "q": "облако",
                "group": str(folder["id"]),
                "limit": 2,
                "cursor": cursor,
            },
        )
        r.raise_for_status()
        return r.json()

    pages = [collect(o) for o in (0, 2, 4, 6)]
    assert [r["total"] for r in pages] == [5] * 4
    assert pages[0]["group_matches"] == {str(folder["id"]): 5}
    assert pages[0]["items"][0]["id"] == str(ids[0])
    assert len({c["id"] for r in pages for c in r["items"]}) == 5
    with transaction() as (db, _):
        db.execute(
            "UPDATE items SET revision=revision+1,embedding=ARRAY[0,1]::real[] WHERE id=%s",
            (ids[1],),
        )
    assert collect(0)["total"] == 4
    client.delete("/items/" + str(ids[2])).raise_for_status()
    assert collect(0)["total"] == 3
    with transaction() as (db, _):
        db.execute("DELETE FROM items WHERE id=ANY(%s)", (ids,))
        db.execute("DELETE FROM groups WHERE id=%s", (folder["id"],))
