import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

import access
import editing
import ingest
import layout
import media
import pipeline
import search
import storage
import vectors
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    FastAPI,
    Header,
    Request,
    UploadFile,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fixtures import Manual
from layout import group, place
from luna import clock, elapsed
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field
from schema import ExtractionV1
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware
from storage import check, digest, garbage_collect, migrate, transaction


@asynccontextmanager
async def lifespan(app):
    storage.pool.open()
    try:
        migrate()
        pipeline.seed()
        pipeline.pending()
        vectors.start()
        ingest.start()
        yield
    finally:
        ingest.stop()
        vectors.stop()
        storage.pool.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["127.0.0.1", "localhost", "testserver"]
    + ([urlsplit(access.origin).hostname] if access.origin else []),
)
api = APIRouter(prefix="/api/v1", dependencies=[Depends(access.guard)])


@app.exception_handler(RequestValidationError)
async def bad_request(request, exc):
    return JSONResponse({"detail": "Проверьте параметры запроса"}, status_code=422)


@app.middleware("http")
async def local(request, call_next):
    if request.method not in ("GET", "HEAD"):
        if request.headers.get("origin") and not access.acceptable(request):
            return JSONResponse({"detail": "Нужен локальный запрос"}, 403)
        if (
            int(request.headers.get("content-length", "0"))
            > storage.VIDEO_LIMIT + 65536
        ):
            return JSONResponse({"detail": "Размер файла ограничен 64 МиБ"}, 413)
    started = clock()
    response = await call_next(request)
    response.headers.append("Server-Timing", f"app;dur={elapsed(started)}")
    if (
        response.status_code < 300
        and request.method in ("POST", "PATCH", "DELETE")
        and getattr(request.state, "space", None) == "shared"
    ):
        await access.changed()
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; worker-src 'self' blob:; frame-ancestors 'none'"
    )
    return response


def space(db, s):
    check(
        db.execute(
            "UPDATE spaces SET revision=revision+1 WHERE id=%s RETURNING id", (s,)
        ).fetchone(),
        "Нет пространства",
        404,
    )


def item(db, i, lock=False):
    row = db.execute(
        "SELECT * FROM items WHERE id=%s" + (" FOR UPDATE" if lock else ""), (i,)
    ).fetchone()
    check(row, "Материал удалён", 404)
    row.pop("search")
    row.pop("embedding")
    return row


def assets(db, i):
    return db.execute(
        "SELECT id,mime,size,seq,frame_time,preview_only,cover_score FROM assets WHERE item_id=%s ORDER BY seq",
        (i,),
    ).fetchall()


@api.get("/health")
def health():
    with transaction() as (db, _):
        db.execute("SELECT 1")
        beat = db.execute(
            "SELECT status FROM heartbeat WHERE updated>now()-interval '25 seconds'"
        ).fetchone()
        return {
            "ok": True,
            "profile": os.getenv("MUNINN_PROFILE", "manual"),
            "worker": beat["status"] if beat else "offline",
            "vectors": vectors.status,
        }


@api.get("/items/{i}")
def detail(i: UUID):
    with transaction() as (db, _):
        row = item(db, i)
        row["assets"] = assets(db, i)
        row["can_codex"] = (
            len(os.getenv("WORKER_SECRET", "")) >= 32
            and (
                row["space_id"] == "demo"
                or (row["space_id"] == "personal" and pipeline.enabled())
            )
            and bool(
                any(not a["preview_only"] for a in row["assets"]) or row["raw_text"]
            )
        )
        row["analysis"] = db.execute(
            "SELECT provider,model FROM extractions WHERE item_id=%s ORDER BY id DESC LIMIT 1",
            (i,),
        ).fetchone()
        row["placements"] = db.execute(
            """SELECT p.*,g.title FROM placements p JOIN groups g ON g.id=p.group_id
            WHERE item_id=%s ORDER BY is_primary DESC""",
            (i,),
        ).fetchall()
        row["corrections"] = db.execute(
            "SELECT * FROM corrections WHERE item_id=%s", (i,)
        ).fetchall()
        row["last_job"] = db.execute(
            "SELECT id,state,attempts,error_code,metrics FROM jobs WHERE item_id=%s AND input_revision=%s",
            (i, row["input_revision"]),
        ).fetchone()
        return row


@api.get("/assets/{a}")
def original(a: UUID, size: int = 0):
    with transaction() as (db, _):
        row = db.execute("SELECT * FROM assets WHERE id=%s", (a,)).fetchone()
        check(
            row
            and size in (0, 160, 512)
            and (not size or row["mime"].startswith("image/")),
            "Нет файла",
            404,
        )
        path = storage.ROOT / (row["storage_key"] + (f".{size}" if size else ""))
        if size and not path.is_file():
            path = storage.ROOT / row["storage_key"]
            size = 0
        check(path.is_file(), "Файл недоступен. Проверьте подключение хранилища.", 410)
        return FileResponse(
            path,
            media_type="image/webp" if size else row["mime"],
        )


class AutoMode(BaseModel):
    automatic: bool


@api.put("/preferences")
def preferences(body: AutoMode):
    with transaction() as (db, _):
        check(pipeline.enabled(), "Нужен профиль local_codex")
        db.execute(
            "UPDATE preferences SET automatic=%s WHERE space_id='personal'",
            (body.automatic,),
        )
        return {"automatic": body.automatic}


def create(s, key, payload, data, duplicate, provider, receive=0, author="local"):
    started = clock()
    requested = provider
    if provider == "auto":
        provider = "local_codex" if s == "personal" and pipeline.enabled() else "manual"
    check(s in ("personal", "demo", "shared"), "Нет пространства", 404)
    check(0 < len(key) <= 160, "Укажите ключ повтора")
    check(
        provider == "manual"
        or (provider == "local_codex" and s == "personal" and pipeline.enabled())
        or (provider == "fixture" and s == "demo"),
        "Недоступный обработчик",
    )
    check(
        isinstance(payload, dict)
        and (set(payload) in ({"text"}, {"url"}) if data is None else not payload),
        "Нужен текст, ссылка или файл",
    )
    raw = payload.get("text")
    url = payload.get("url")
    if data is None:
        value = next(iter(payload.values()))
        check(
            isinstance(value, str)
            and value.strip()
            and len(value) <= 100000
            and "\0" not in value,
            "Проверьте длину и формат текста",
        )
        if url:
            try:
                parts = urlsplit(url)
                check(
                    parts.scheme in ("http", "https")
                    and parts.hostname
                    and not parts.username
                    and len(url) < 4096,
                    "Нужна ссылка HTTP или HTTPS",
                )
            except ValueError:
                check(False, "Проверьте ссылку")
    h = digest(
        (requested + json.dumps(payload, sort_keys=True)).encode() + (data or b"")
    )
    with transaction() as (db, store):
        space(db, s)
        old = db.execute(
            "SELECT * FROM requests WHERE space_id=%s AND idempotency_key=%s", (s, key)
        ).fetchone()
        if old:
            check(
                old["payload_hash"] == h,
                "Ключ уже использован для другого материала",
                409,
            )
            return item(db, old["result_item_id"])
        if provider == "local_codex" and not ingest.automatic(db):
            provider = "manual"
        preparing = provider == "local_codex" and bool(
            url or (data and media.video_type(data))
        )
        if data is not None and not duplicate:
            match = db.execute(
                """SELECT item_id FROM assets JOIN items ON items.id=item_id
                WHERE space_id=%s AND sha256=%s LIMIT 1""",
                (s, digest(data)),
            ).fetchone()
            if match:
                check(False, {"duplicate": str(match["item_id"])}, 409)
        title = (
            raw.strip().splitlines()[0][:120]
            if raw
            else parts.hostname
            if url
            else "Видеоролик"
            if data and media.video_type(data)
            else "Снимок"
        )
        state = (
            "queued"
            if preparing
            else "link_only"
            if url
            else "manual"
            if provider == "manual"
            else "queued"
        )
        i = db.execute(
            """INSERT INTO items(author_id,space_id,title,raw_text,source_url,state,provider,search)
            VALUES(%s,%s,%s,%s,%s,%s,%s,to_tsvector('russian',%s)) RETURNING id""",
            (
                author,
                s,
                title,
                raw,
                url,
                state,
                provider,
                title + " " + (raw or url or ""),
            ),
        ).fetchone()["id"]
        if data is not None:
            store.add(db, i, data, defer=preparing)
        if preparing:
            db.execute("UPDATE items SET preparing=true WHERE id=%s", (i,))
        if raw and provider == "manual":
            note = Manual().extract(
                {"text-1": raw}, ExtractionV1.model_json_schema(), None
            )
            db.execute(
                "UPDATE items SET fields=%s WHERE id=%s", (Jsonb(note.model_dump()), i)
            )
        db.execute("INSERT INTO requests VALUES(%s,%s,%s,%s)", (s, key, h, i))
        place(db, s, i, group(db, s, "Недавние"))
        if state == "queued" and not preparing:
            trace = pipeline.queue_job(
                db, i, 1, {"receive_ms": receive, "save_ms": elapsed(started)}
            )
        result = item(db, i)
        if state == "queued" and not preparing:
            result["trace"] = trace
        return result


@api.post("/spaces/{s}/items", status_code=201)
async def add(
    s: str,
    request: Request,
    background: BackgroundTasks,
    idempotency_key: str = Header(),
    duplicate: bool = False,
    provider: str = "auto",
):
    start = clock()
    if request.headers.get("content-type", "").startswith("multipart/form-data"):
        async with request.form(max_files=1, max_fields=1) as form:
            f = form.get("file")
            check(hasattr(f, "read"), "Выберите файл")
            data = await f.read(storage.VIDEO_LIMIT + 1)
            payload = {}
    else:
        try:
            payload = await request.json()
        except ValueError:
            check(False, "Некорректный JSON")
        data = None
    if provider == "fixture":
        background.add_task(pipeline.pending)
    result = await run_in_threadpool(
        create,
        s,
        idempotency_key,
        payload,
        data,
        duplicate,
        provider,
        elapsed(start),
        request.state.account["id"],
    )
    result["request_ms"] = elapsed(start)
    return result


def enqueue(db, row, provider, preparing=False):
    i = row["id"]
    db.execute("DELETE FROM jobs WHERE item_id=%s", (i,))
    if (
        provider == "local_codex"
        and row["space_id"] == "personal"
        and not ingest.automatic(db)
    ):
        provider = "manual"
        preparing = False
    db.execute("UPDATE items SET preparing=%s WHERE id=%s", (preparing, i))
    state = "manual" if provider == "manual" else "queued"
    rev = db.execute(
        """UPDATE items SET state=%s,provider=%s,revision=revision+1,input_revision=input_revision+1
        WHERE id=%s RETURNING input_revision""",
        (state, provider, i),
    ).fetchone()["input_revision"]
    if state == "queued" and not preparing:
        pipeline.queue_job(db, i, rev, {})
    return item(db, i)


@api.post("/items/{i}/assets")
def attach(i: UUID, file: UploadFile, background: BackgroundTasks):
    background.add_task(pipeline.pending)
    with transaction() as (db, store):
        row = item(db, i, True)
        data = file.file.read(storage.VIDEO_LIMIT + 1)
        preparing = (
            row["space_id"] == "personal"
            and ingest.automatic(db)
            and bool(media.video_type(data))
        )
        store.add(db, i, data, defer=preparing)
        return enqueue(
            db,
            row,
            ("local_codex" if pipeline.enabled() else "manual")
            if row["space_id"] == "personal"
            else row["provider"],
            preparing,
        )


class Cover(BaseModel):
    asset: UUID
    revision: int


@api.patch("/items/{i}/cover")
def cover(i: UUID, body: Cover):
    with transaction() as (db, _):
        row = item(db, i, True)
        check(
            row["revision"] == body.revision,
            "Карточка изменилась. Откройте её заново",
            409,
        )
        check(
            db.execute(
                "SELECT id FROM assets WHERE id=%s AND item_id=%s AND frame_time IS NOT NULL AND mime LIKE 'image/%%'",
                (body.asset, i),
            ).fetchone(),
            "Этот кадр не принадлежит материалу",
            404,
        )
        db.execute(
            "UPDATE items SET cover_id=%s,cover_manual=true,revision=revision+1 WHERE id=%s",
            (body.asset, i),
        )
        return {"ok": True}


class Move(BaseModel):
    x: float = Field(ge=-1e7, le=1e7)
    y: float = Field(ge=-1e7, le=1e7)
    version: int


@api.patch("/items/{i}/placement")
def move(i: UUID, body: Move):
    with transaction() as (db, _):
        space(db, item(db, i)["space_id"])
        row = db.execute(
            """UPDATE placements SET x=%s,y=%s,pinned=true,version=version+1
           WHERE item_id=%s AND version=%s AND is_primary RETURNING *""",
            (body.x, body.y, i, body.version),
        ).fetchone()
        if not row:
            return JSONResponse(
                {
                    "detail": "Позиция уже изменилась",
                    "current": json.loads(
                        json.dumps(detail(i)["placements"][0], default=str)
                    ),
                },
                409,
            )
        return row


@api.delete("/items/{i}")
def delete(i: UUID):
    with transaction() as (db, _):
        space(db, item(db, i)["space_id"])
        db.execute(
            "INSERT INTO trash SELECT storage_key FROM assets WHERE item_id=%s", (i,)
        )
        db.execute("DELETE FROM items WHERE id=%s", (i,))
    garbage_collect()
    return {"deleted": True}


@api.post("/items/{i}/retry")
def retry(i: UUID, background: BackgroundTasks, provider: str | None = None):
    with transaction() as (db, _):
        row = item(db, i, True)
        provider = provider or row["provider"]
        if row["preparing"]:
            return row
        if (
            row["source_url"]
            and not row["raw_text"]
            and not any(not a["preview_only"] for a in assets(db, i))
        ):
            if row["space_id"] == "personal" and ingest.automatic(db):
                return enqueue(db, row, "local_codex", True)
            return row
        check(
            provider == "manual"
            or (
                row["space_id"] == "personal"
                and provider == "local_codex"
                and pipeline.enabled()
            )
            or (row["space_id"] == "demo" and provider in ("fixture", "local_codex")),
            "Нет такого обработчика",
        )
        if provider == "local_codex":
            check(
                len(os.getenv("WORKER_SECRET", "")) >= 32
                and (
                    row["space_id"] == "demo"
                    or (row["space_id"] == "personal" and pipeline.enabled())
                ),
                "Локальный профиль не подключён",
            )
        if provider == "fixture":
            background.add_task(pipeline.pending)
        return enqueue(db, row, provider)


class Source(BaseModel):
    revision: int | None = None
    text: str | None = Field(default=None, max_length=50000)


@api.post("/items/{i}/transcribe")
def transcribe(i: UUID):
    with transaction() as (db, _):
        current = item(db, i)
        check(current["space_id"] == "personal", "Только для личных материалов", 403)
        asset = db.execute(
            "SELECT storage_key FROM assets WHERE item_id=%s AND mime LIKE 'video/%%' ORDER BY seq LIMIT 1",
            (i,),
        ).fetchone()
        check(asset, "Нужен ролик")
    caption = ingest.speech(asset["storage_key"])
    check(caption, "Не удалось выделить речь. Добавьте текст вручную.")
    return {"text": caption}


@api.post("/items/{i}/source")
def import_source(i: UUID, body: Source):
    with transaction() as (db, _):
        current = item(db, i)
        check(
            current["space_id"] != "demo"
            and (
                not current["raw_text"]
                or (
                    body.text
                    and body.revision == current["revision"]
                    and current["origin_info"].get("speech") == "recognized"
                )
            ),
            "Текст уже сохранён",
            409,
        )
        check(current["source_url"] or assets(db, i), "Нужен исходник")
    if body.text is None:
        check(
            current["space_id"] == "personal" and current["source_url"], "Укажите текст"
        )
        text = media.fetch_text(current["source_url"])
    else:
        text = body.text.strip()
    check(text and chr(0) not in text, "Проверьте текст")
    with transaction() as (db, _):
        row = item(db, i, True)
        check(
            not row["raw_text"]
            or (
                body.revision == row["revision"]
                and current["input_revision"] == row["input_revision"]
            ),
            "Текст уже сохранён",
            409,
        )
        db.execute(
            """UPDATE items SET raw_text=%s,embedding=NULL,
        search=to_tsvector('russian',title || ' ' || %s) WHERE id=%s""",
            (text, text, i),
        )
        return enqueue(
            db,
            row,
            "local_codex"
            if pipeline.enabled() and row["space_id"] == "personal"
            else "manual",
        )


api.include_router(search.router)
api.include_router(editing.router)
api.include_router(layout.router)
api.include_router(pipeline.router)
app.include_router(access.router, prefix="/api/v1")
app.include_router(api)
if Path("dist").is_dir():
    app.mount("/", StaticFiles(directory="dist", html=True))
