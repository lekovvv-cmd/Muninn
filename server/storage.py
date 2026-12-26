import hashlib
import os
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from PIL import Image, ImageOps
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

pool = ConnectionPool(
    open=False,
    min_size=1,
    max_size=8,
    timeout=10,
    kwargs={"row_factory": dict_row},
    check=ConnectionPool.check_connection,
)
ROOT = Path(os.getenv("BLOB_ROOT", "blobs"))
LIMIT = 15 * 1024**2
VIDEO_LIMIT = 64 * 1024**2


def check(ok, message, status=422):
    if not ok:
        raise HTTPException(status, message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


class BlobStore:
    def __init__(self):
        self.created = []

    def add(
        self,
        db,
        item_id,
        data,
        frame_time=None,
        defer=False,
        preview_only=False,
        end=False,
    ):
        from media import cover_quality, frames, video_type

        mime = video_type(data)
        if mime:
            check(len(data) <= VIDEO_LIMIT, "Видео больше 64 МиБ", 413)
            samples = frames(data, mime, probe=defer)
            key = uuid4().hex
            self.created.append(key)
            (ROOT / key).write_bytes(data)
            self.register(db, item_id, key, mime, data, None)
            seen = []
            for seconds, frame in samples:
                # Keep every proof frame, but omit look-alikes from automatic cover selection.
                with Image.open(BytesIO(frame)) as image:
                    thumb = image.convert("L").resize((24, 16)).tobytes()
                repeated = any(
                    sum(abs(a - b) for a, b in zip(old, thumb)) < len(thumb) * 3
                    for old in seen
                )
                seen.append(thumb)
                self.add(
                    db,
                    item_id,
                    frame,
                    seconds,
                    end=repeated or (len(samples) > 2 and seconds == samples[-1][0]),
                )
            return

        check(len(data) <= LIMIT, "Файл больше 15 МиБ", 413)
        try:
            with Image.open(BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as im:
                check(im.width * im.height <= 30_000_000, "Изображение больше 30 Мп")
                check(
                    not getattr(im, "is_animated", False),
                    "Выберите неподвижное изображение",
                )
                mime = Image.MIME[im.format]
                im.verify()
            with Image.open(BytesIO(data)) as im:
                preview = ImageOps.exif_transpose(im).convert("RGB")
                aspect = preview.width / preview.height
                preview.thumbnail((512, 512))
                score = (
                    (-1.0 if end else cover_quality(preview))
                    if frame_time is not None
                    else (0.0 if preview_only else 1000.0)
                )
        except HTTPException:
            raise
        except Exception:  # noqa: BLE001 — граница декодера недоверенного файла
            raise HTTPException(
                422, "Не удалось прочитать изображение. Нужен PNG, JPEG или WebP"
            )
        key = uuid4().hex
        self.created.append(key)
        (ROOT / key).write_bytes(data)
        for size in (512, 160):
            preview.thumbnail((size, size))
            preview.save(ROOT / f"{key}.{size}", "WEBP", quality=83, method=0)
        self.register(db, item_id, key, mime, data, frame_time)
        asset = db.execute(
            "UPDATE assets SET aspect=%s,cover_score=%s,preview_only=%s WHERE storage_key=%s RETURNING id",
            (aspect, score, preview_only, key),
        ).fetchone()
        if score < 0:
            return asset["id"]
        db.execute(
            """UPDATE items SET cover_id=%s WHERE id=%s AND NOT cover_manual
            AND (cover_id IS NULL OR %s>=coalesce((SELECT cover_score FROM assets WHERE id=items.cover_id),-2))""",
            (asset["id"], item_id, score),
        )
        return asset["id"]

    @staticmethod
    def register(db, item_id, key, mime, data, frame_time):
        db.execute(
            """INSERT INTO assets(item_id,storage_key,mime,size,sha256,frame_time,seq)
          SELECT %s,%s,%s,%s,%s,%s,coalesce(max(seq),0)+1 FROM assets WHERE item_id=%s""",
            (item_id, key, mime, len(data), digest(data), frame_time, item_id),
        )

    @staticmethod
    def remove(key):
        for suffix in ("", ".512", ".160"):
            (ROOT / (key + suffix)).unlink(missing_ok=True)


@contextmanager
def transaction():
    store = BlobStore()
    try:
        with pool.connection() as db:
            yield db, store
    except Exception:
        for key in store.created:
            store.remove(key)
        raise


def garbage_collect():
    with transaction() as (db, store):
        for row in db.execute(
            "SELECT storage_key FROM trash FOR UPDATE SKIP LOCKED"
        ).fetchall():
            store.remove(row["storage_key"])
            db.execute("DELETE FROM trash WHERE storage_key=%s", (row["storage_key"],))


def migrate():
    ROOT.mkdir(exist_ok=True, parents=True)
    with transaction() as (db, _):
        db.execute("SELECT pg_advisory_xact_lock(31436)")
        db.execute(
            "CREATE TABLE IF NOT EXISTS migrations(name text PRIMARY KEY, applied timestamptz DEFAULT now())"
        )
        for path in sorted(Path("migrations").glob("*.sql")):
            if db.execute(
                "INSERT INTO migrations(name) VALUES(%s) ON CONFLICT DO NOTHING RETURNING name",
                (path.name,),
            ).fetchone():
                db.execute(path.read_text(encoding="utf-8"))
    garbage_collect()
