"""Долговечное состояние подготовки в items. Один потребитель на процесс API."""

import logging
import os
import threading
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

import media
import pipeline
import storage
import vectors
from fastapi import HTTPException
from psycopg import Error
from psycopg.types.json import Jsonb
from storage import transaction

stop_event = threading.Event()
worker = None


def automatic(db):
    return (
        pipeline.enabled()
        and db.execute(
            "SELECT automatic FROM preferences WHERE space_id='personal'"
        ).fetchone()["automatic"]
    )


def start():
    global worker
    if pipeline.enabled() and os.getenv("MUNINN_IMPORT", "1") == "1":
        stop_event.clear()
        worker = threading.Thread(target=loop, daemon=True)
        worker.start()


def stop():
    stop_event.set()
    if worker:
        worker.join(timeout=2)


def speech(key):
    if not Path("/weights/whisper/model.bin").is_file():
        raise HTTPException(503, "Локальная модель речи недоступна")
    try:
        return vectors.infer("speech", str(storage.ROOT / key)).strip()
    except (OSError, ValueError, KeyError) as exc:
        raise HTTPException(503, "Не удалось обработать речь") from exc


def prepare():
    with transaction() as (db, _):
        row = db.execute("""SELECT i.id,i.input_revision,i.source_url,i.raw_text,i.origin_info,a.storage_key,a.mime FROM items i
        LEFT JOIN LATERAL (SELECT storage_key,mime FROM assets WHERE item_id=i.id AND mime LIKE 'video/%%' ORDER BY seq DESC LIMIT 1) a ON true
        WHERE preparing AND space_id='personal' AND provider='local_codex'
        AND (SELECT automatic FROM preferences WHERE space_id='personal') ORDER BY created_at LIMIT 1""").fetchone()
    if not row:
        return False
    info = dict(row["origin_info"]) if row["storage_key"] else {}
    info.pop("issue", None)
    started = time.perf_counter()
    caption = row["raw_text"]
    frames = []
    video = None
    try:
        if row["source_url"] and not row["storage_key"]:
            info["media"] = "link"
            caption = media.fetch_text(row["source_url"], info)
            video = info.pop("_video", None)
        if video or row["storage_key"]:
            data = video or (storage.ROOT / row["storage_key"]).read_bytes()
            with vectors._lock:
                frames = media.frames(data, media.video_type(data), adaptive=True)
            info.update(media="video", frames=len(frames))
            try:
                if video:
                    with NamedTemporaryFile() as tmp:
                        tmp.write(video)
                        tmp.flush()
                        spoken = speech(tmp.name)
                else:
                    spoken = speech(row["storage_key"])
                info["speech"] = "recognized" if spoken else "silent"
                if spoken:
                    caption = ((caption + "\n\nРечь\n") if caption else "") + spoken
            except HTTPException:
                info["speech"] = "unavailable"
    except (HTTPException, OSError, ValueError) as exc:
        info["issue"] = (
            str(exc.detail)
            if isinstance(exc, HTTPException)
            else "Не удалось открыть источник"
        )
    poster = info.pop("_poster", None)
    if stop_event.is_set():
        return False
    with transaction() as (db, store):
        current = db.execute(
            """SELECT id FROM items WHERE id=%s AND preparing AND input_revision=%s FOR UPDATE""",
            (row["id"], row["input_revision"]),
        ).fetchone()
        if not current or not automatic(db):
            return False
        i = row["id"]
        if video and frames:
            store.add(db, i, video, defer=True)
        if (
            poster
            and not db.execute(
                "SELECT id FROM assets WHERE item_id=%s AND preview_only", (i,)
            ).fetchone()
        ):
            try:
                store.add(db, i, poster, preview_only=True)
                info["poster"] = True
            except HTTPException:
                info["poster"] = False
        for seconds, frame in frames:
            store.add(
                db, i, frame, seconds, end=len(frames) > 2 and seconds == frames[-1][0]
            )
        title = info.get("title")
        if title:
            db.execute(
                "UPDATE items SET title=%s WHERE id=%s AND NOT EXISTS(SELECT 1 FROM corrections WHERE item_id=%s AND field_path='title')",
                (title, i, i),
            )
        usable = bool(frames or caption)
        state = "queued" if usable else ("link_only" if row["source_url"] else "failed")
        db.execute(
            """UPDATE items SET state=%s,preparing=false,origin_info=%s,raw_text=%s,
            revision=revision+1,embedding=NULL,search=search||to_tsvector('russian',%s) WHERE id=%s""",
            (
                state,
                Jsonb(info),
                caption or None,
                (title or "") + " " + (caption or ""),
                i,
            ),
        )
        if usable:
            pipeline.queue_job(
                db,
                i,
                row["input_revision"],
                {"ingest_ms": round((time.perf_counter() - started) * 1000, 1)},
            )
    return True


def loop():
    while not stop_event.wait(0.65):
        try:
            prepare()
        except (Error, RuntimeError, OSError, ValueError, HTTPException) as exc:
            logging.getLogger(__name__).warning(
                "Preparation interrupted (%s)", type(exc).__name__
            )
            stop_event.wait(6)
