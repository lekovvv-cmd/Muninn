import json
from types import SimpleNamespace

import layout
import links
import pytest
from fastapi import HTTPException
from media import cover_quality
from PIL import Image, ImageDraw, ImageFilter
from schema import ExtractionV1


def test_normalized():
    assert (
        links.canonical(
            "https://m.tiktok.com/@author/video/1234567890123456789/?ref=tracking"
        )
        == "https://www.tiktok.com/@author/video/1234567890123456789"
    )
    for host in ("m.youtube.com/shorts/abcdefghijk", "youtu.be/abcdefghijk"):
        assert (
            links.canonical("https://" + host + "?foo=bar")
            == "https://www.youtube.com/watch?v=abcdefghijk"
        )
    assert links.platform("tiktok.com.invalid") == "web"


def test_tiktok_metadata_accumulates(monkeypatch, client):
    from pathlib import Path
    from uuid import uuid4

    import ingest
    import pipeline
    import storage
    from tests.test_night import clip

    movie = clip(32, None)
    thumb = Path("demo/salad.png").read_bytes()
    num = "7234567890123456789"
    post = {
        "id": num,
        "desc": "Помидоры 210 г и перец. Нарезать, смешать с маслом.",
        "video": {
            "cover": "https://photo.invalid/cover",
            "downloadAddr": "https://cdn.invalid/movie",
            "subtitleInfos": [
                {
                    "Url": "https://captions.invalid/ru.vtt",
                    "url": "https://captions.invalid/ru.vtt",
                }
            ],
        },
    }

    def fetch(url, kind, deadline):
        if kind == "page":
            doc = {
                "__DEFAULT_SCOPE__": {
                    "webapp.video-detail": {"itemInfo": {"itemStruct": post}}
                }
            }
            return (
                '<title>Овощи</title><script id="__UNIVERSAL_DATA_FOR_REHYDRATION__">'
                + json.dumps(doc)
                + "</script>",
                "https://www.tiktok.com/@chef/video/" + num,
                "text/html",
            )
        if kind == "video":
            return movie, url, "video/mp4"
        if kind == "poster":
            return thumb, url, "image/png"
        if kind == "track":
            return "WEBVTT\n00:00:01.00 --> 00:00:02.00\nНарезаем", url, "text/vtt"
        raise HTTPException(404)

    monkeypatch.setattr(links, "request", fetch)
    info = {}
    raw = links.fetch_text("https://vm.tiktok.com/abc/", info)
    assert (
        info["description"] and info["subtitles"] and info["_poster"] and info["_video"]
    )
    assert "210 г" in raw and "Нарезаем" in raw and "-->" in raw
    monkeypatch.setenv("MUNINN_PROFILE", "local_codex")
    client.put("/preferences", json={"automatic": True}).raise_for_status()

    def transcript(key):
        assert Path(key).read_bytes() == movie
        return "[0.5 с] Смешиваем"

    monkeypatch.setattr(ingest, "speech", transcript)
    saved = (
        client.post(
            "/spaces/personal/items",
            json={"url": "https://vm.tiktok.com/abc/"},
            headers={"Idempotency-Key": uuid4().hex},
        )
        .raise_for_status()
        .json()
    )
    path = "/items/" + saved["id"]
    try:
        assert ingest.prepare()
        result = client.get(path).raise_for_status().json()
        assert result["state"] == "queued" and not result["preparing"]
        assert all(
            t in result["raw_text"] for t in ("210 г", "Нарезаем", "Смешиваем", "0.5 с")
        )
        originals = result["assets"]
        assert client.get("/assets/" + originals[0]["id"]).content == movie
        poster = next(a for a in originals if a["preview_only"])
        assert client.get("/assets/" + poster["id"]).content == thumb
        frames = [a for a in originals if a["frame_time"] is not None]
        assert len(frames) >= 2 and result["origin_info"]["frames"] == len(frames)
        with storage.transaction() as (db, _):
            data = pipeline.sources(db, result)
            assert (
                len(data) == 1 + len(frames)
                and "image-" + str(poster["seq"]) not in data
            )
        assert (
            client.patch(
                path + "/cover",
                json={"asset": poster["id"], "revision": result["revision"]},
            ).status_code
            == 404
        )
        replacement = {"asset": frames[-1]["id"], "revision": result["revision"]}
        client.patch(path + "/cover", json=replacement).raise_for_status()
        assert client.patch(path + "/cover", json=replacement).status_code == 409
        changed = client.get(path).json()
        assert (
            changed["assets"] == originals
            and changed["cover_id"] == replacement["asset"]
        )
    finally:
        client.delete(path).raise_for_status()
    assert all(client.get("/assets/" + a["id"]).status_code == 404 for a in originals)
    post["videoControl"] = {"preventDownload": True}
    info = {}
    links.fetch_text("https://vm.tiktok.com/abc/", info)
    assert "_video" not in info


def test_title_alone(monkeypatch):
    def fetch(url, kind, deadline):
        if kind == "page":
            return "<title>Торт</title>", url, "text/html"
        if kind == "json":
            return json.dumps({"title": "Торт"}), url, "application/json"
        raise HTTPException(403)

    monkeypatch.setattr(links, "request", fetch)
    info = {}
    with pytest.raises(HTTPException):
        links.fetch_text("https://m.youtube.com/shorts/abcdefghijk", info)
    assert info["title"] == "Торт"


def test_reconcile():
    ing = SimpleNamespace(name="Кукуруза", amount_text="120 г", evidence_id="1")
    source = "Кукуруза 120 г"
    result = SimpleNamespace(
        evidence=[SimpleNamespace(id="1", text=source)],
        ingredients=[ing],
        composition="complete",
    )
    ExtractionV1.reconcile(result, source)
    assert ing.amount_text == "120 г"
    ExtractionV1.reconcile(result, source + "\nРечь\nКукуруза 160 г")
    assert ing.amount_text is None and result.composition == "partial"
    ing.amount_text = "220 г"
    ExtractionV1.reconcile(result, source)
    assert ing.amount_text is None


def test_shorts_public_track(monkeypatch):
    def fetch(url, kind, deadline):
        if kind == "page":
            player = {
                "videoDetails": {"videoId": "abcdefghijk", "title": "Мастерская"},
                "playabilityStatus": {"status": "OK"},
                "captions": {
                    "playerCaptionsTracklistRenderer": {
                        "captionTracks": [
                            {"baseUrl": "https://captions.invalid/file?lang=ru"}
                        ]
                    }
                },
            }
            return (
                "<script>var ytInitialPlayerResponse = "
                + json.dumps(player)
                + ";</script>",
                url,
                "text/html",
            )
        if kind == "track":
            assert url.endswith("&fmt=vtt")
            return "WEBVTT\n00:00:01.00 --> 00:00:02.00\nСборка", url, "text/vtt"
        raise HTTPException(403)

    monkeypatch.setattr(links, "request", fetch)
    info = {}
    assert "Сборка" in links.fetch_text(
        "https://m.youtube.com/shorts/abcdefghijk", info
    )
    assert (
        info["subtitles"] and info["title"] == "Мастерская" and not info["description"]
    )


def test_scoring():
    im = Image.new("L", (220, 220))
    assert cover_quality(im) < 0
    d = ImageDraw.Draw(im)
    for x in range(0, 200, 12):
        d.rectangle((x, 10, x + 6, 200), fill=210)
    assert cover_quality(im) > 0
    assert cover_quality(im.filter(ImageFilter.GaussianBlur(radius=10))) < 0


def test_layout_growth():
    taken = []
    for n in range(1, 22):
        w, h = 256 * (n % 4 + 1), 260 * (n % 3 + 1)
        x, y = layout.origin(taken, w, h)
        rect = (x, y, x + w, y + h)
        assert all(layout.apart(rect, r) for r in taken)
        taken.append(rect)


def test_compact_state(client):
    from uuid import uuid4

    import storage

    path = "/spaces/personal/compact"
    ids = [
        client.post(
            "/spaces/personal/items",
            json={"text": "Сцена " + uuid4().hex},
            headers={"Idempotency-Key": uuid4().hex},
        ).json()["id"]
        for _ in range(3)
    ]
    try:
        with storage.transaction() as (db, _):
            db.execute(
                "UPDATE placements SET pinned=true,x=2100,y=1200 WHERE item_id=%s",
                (ids[0],),
            )
            db.execute(
                "UPDATE placements SET x=3000,y=-4000 WHERE item_id=%s", (ids[1],)
            )

        def coords():
            with storage.transaction() as (db, _):
                return {
                    str(p["item_id"]): (p["x"], p["y"])
                    for p in db.execute(
                        "SELECT item_id,x,y FROM placements WHERE item_id=ANY(%s::uuid[]) AND is_primary",
                        (ids,),
                    )
                }

        before = coords()
        plan = client.get(path).json()
        assert plan["fixed"] and plan["moves"] and coords() == before
        change = {"token": plan["token"]}
        response = client.post(path, json=change)
        assert response.status_code == 200, response.text
        assert coords()[ids[0]] == before[ids[0]] and coords() != before
        assert client.post(path, json=change).status_code == 409
        next_plan = client.get(path).json()
        assert next_plan["undo"]
        assert (
            client.post(
                path + "?undo=true", json={"token": next_plan["token"]}
            ).status_code
            == 200
        )
        assert coords() == before
    finally:
        for i in ids:
            client.delete("/items/" + i)


def test_late_import_does_not_restore_deleted_card(client, monkeypatch):
    from uuid import uuid4

    import ingest
    import media

    monkeypatch.setenv("MUNINN_PROFILE", "local_codex")
    client.put("/preferences", json={"automatic": True}).raise_for_status()
    row = client.post(
        "/spaces/personal/items",
        json={"url": "https://vm.tiktok.com/QA/"},
        headers={"Idempotency-Key": uuid4().hex},
    ).json()
    path = "/items/" + row["id"]

    def fetch(url, info):
        client.delete(path).raise_for_status()
        return "Тестовое описание после отмены"

    monkeypatch.setattr(media, "fetch_text", fetch)
    assert row["preparing"] and not ingest.prepare()
    assert client.get(path).status_code == 404


def test_group_cache_changes_on_commit(client):
    from uuid import uuid4

    from search import groups
    from storage import transaction

    path = "/spaces/personal/items"

    def count():
        return sum(g["main_count"] for g in client.get(path).json()["groups"])

    n = count()
    assert count() == n
    row = client.post(
        path, json={"text": "Новая карточка"}, headers={"Idempotency-Key": uuid4().hex}
    ).json()
    try:
        assert count() == n + 1
        with transaction() as (db, _):
            db.execute("UPDATE placements SET x=22000 WHERE item_id=%s", (row["id"],))
            assert max(g["x1"] or 0 for g in groups(db, "personal")) >= 22000
        assert max(g["x1"] or 0 for g in client.get(path).json()["groups"]) >= 22000
    finally:
        client.delete("/items/" + row["id"]).raise_for_status()
    assert count() == n
