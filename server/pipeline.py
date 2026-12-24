import base64
import json
import os
import secrets
from io import BytesIO
from typing import Literal
from uuid import UUID, uuid4

import storage
from fastapi import APIRouter, Depends, Header
from fixtures import GROUPS, Fixture, catalog
from layout import group, place, related
from luna import MODEL, clock, elapsed
from PIL import Image, ImageChops, ImageOps
from psycopg.types.json import Jsonb
from pydantic import BaseModel
from schema import ExtractionV1, Organization
from search import index
from storage import check, digest, transaction

BOOT = uuid4()


def enabled():
    return os.getenv("MUNINN_PROFILE") == "local_codex"


def queue_job(db, i, revision, metrics):
    return db.execute(
        """INSERT INTO jobs(item_id,input_revision,metrics,queued,boot)
    VALUES(%s,%s,%s,%s,%s) RETURNING id""",
        (i, revision, Jsonb(metrics), clock(), BOOT),
    ).fetchone()["id"]


def cache_key(db, row):
    key = [
        row["space_id"],
        MODEL,
        "analysis-night-2",
        row["input_revision"],
        sources(db, row, True),
    ]
    return digest(json.dumps(key, sort_keys=True).encode())


def authorize(authorization: str = Header("")):
    expected = os.getenv("WORKER_SECRET", "")
    check(
        len(expected) >= 32
        and secrets.compare_digest(
            authorization.encode(), ("Bearer " + expected).encode()
        ),
        "Обработчик не подключён",
        403,
    )


router = APIRouter(prefix="/worker", dependencies=[Depends(authorize)])


def sources(db, row, hashes=False):
    data = {"text-1": row["raw_text"]} if row["raw_text"] else {}
    for a in db.execute(
        "SELECT seq,sha256 FROM assets WHERE item_id=%s AND (mime LIKE 'image/%%' OR %s)",
        (row["id"], hashes),
    ):
        data["image-" + str(a["seq"])] = a["sha256"] if hashes else None
    return data


def apply_result(db, row, result, org=None, metrics=None):
    t = clock()
    s, i = row["space_id"], row["id"]
    result.verify(sources(db, row))
    fields = result.model_dump()
    db.execute(
        """INSERT INTO extractions(item_id,input_revision,schema_version,provider,model,result_json,cache_key,organization)
        VALUES(%s,%s,1,%s,%s,%s,%s,%s)""",
        (
            i,
            row["input_revision"],
            row["provider"],
            MODEL if row["provider"] == "local_codex" else "demo-v1",
            Jsonb(fields),
            cache_key(db, row) if row["provider"] == "local_codex" else None,
            Jsonb(org),
        ),
    )
    index(db, i, fields)
    if metrics is not None:
        metrics["index_ms"] = elapsed(t)
    t = clock()
    db.execute("UPDATE items SET state='ready' WHERE id=%s", (i,))
    groups = {
        str(g["id"]): g
        for g in db.execute("SELECT * FROM groups WHERE space_id=%s", (s,))
    }
    if row["provider"] == "fixture":
        topic = result.topics[0]
        place(db, s, i, group(db, s, topic))
    elif org:
        proposal = Organization.model_validate(org)
        primary = proposal.primary_group_id
        title = proposal.proposal_title
        if primary in groups:
            place(db, s, i, groups[primary])
        elif not primary and title and title.strip() and len(title) <= 80:
            place(db, s, i, group(db, s, title))
        for gid in proposal.related_group_ids:
            if gid in groups:
                related(db, s, i, gid, False)
        subtopic(db, s, i, result.topics)
    if metrics is not None:
        metrics["group_ms"] = elapsed(t)


def fixture_source(db, row):
    source = sources(db, row, True)
    # Буфер обмена может перекодировать PNG. Сверяем размер и все пиксели.
    if row["space_id"] == "demo" and list(source) == ["image-1"]:
        path = db.execute(
            "SELECT storage_key FROM assets WHERE item_id=%s", (row["id"],)
        ).fetchone()
        with Image.open(storage.ROOT / path["storage_key"]) as img:
            for _, data, _ in catalog:
                if not data:
                    continue
                with Image.open(BytesIO(data)) as ref:
                    if (
                        img.size == ref.size
                        and ImageChops.difference(
                            img.convert("RGBA"), ref.convert("RGBA")
                        ).getbbox(alpha_only=False)
                        is None
                    ):
                        return {"image-1": digest(data)}
    return source


def fixture(db, row):
    try:
        result = Fixture().extract(
            fixture_source(db, row), ExtractionV1.model_json_schema(), None
        )
        apply_result(db, row, result)
        db.execute(
            "UPDATE jobs SET state='done',attempts=1 WHERE item_id=%s", (row["id"],)
        )
    except ValueError:
        db.execute(
            "UPDATE items SET state='failed',revision=revision+1 WHERE id=%s",
            (row["id"],),
        )
        db.execute(
            "UPDATE jobs SET state='failed',attempts=1,error_code='unknown' WHERE item_id=%s",
            (row["id"],),
        )


def restore_demo(db):
    bundled = {digest(data): data for _, data, _ in catalog if data}
    for asset in db.execute("""SELECT storage_key,sha256 FROM assets a JOIN items i ON i.id=a.item_id
            WHERE i.space_id='demo' AND i.provider='fixture'"""):
        data = bundled.get(asset["sha256"])
        if not data:
            continue
        key = asset["storage_key"]
        for size in (0, 512, 160):
            target = storage.ROOT / (f"{key}.{size}" if size else key)
            if target.is_file():
                continue
            temp = storage.ROOT / uuid4().hex
            try:
                if size:
                    with Image.open(BytesIO(data)) as original:
                        preview = ImageOps.exif_transpose(original).convert("RGB")
                        preview.thumbnail((512, 512))
                        preview.thumbnail((size, size))
                        preview.save(temp, "WEBP", quality=83, method=0)
                else:
                    temp.write_bytes(data)
                temp.replace(target)
            finally:
                temp.unlink(missing_ok=True)


def seed():
    with transaction() as (db, store):
        if not db.execute(
            "INSERT INTO migrations(name) VALUES ('demo-v1') ON CONFLICT DO NOTHING RETURNING name"
        ).fetchone():
            restore_demo(db)
            return
        for title in GROUPS.values():
            group(db, "demo", title)
        for text, data, _ in reversed(catalog):
            row = db.execute(
                """INSERT INTO items(space_id,title,raw_text,state,provider) VALUES('demo','Пример',%s,'queued','fixture') RETURNING *""",
                (text,),
            ).fetchone()
            if data:
                store.add(db, row["id"], data)
            fixture(db, row)


def pending():
    with transaction() as (db, _):
        db.execute("SELECT id FROM spaces WHERE id='demo' FOR UPDATE")
        for row in db.execute(
            "SELECT * FROM items WHERE provider='fixture' AND state='queued' FOR UPDATE SKIP LOCKED"
        ).fetchall():
            fixture(db, row)


class Beat(BaseModel):
    status: Literal[
        "ready",
        "cli",
        "login",
        "unavailable",
        "model",
        "isolation",
        "timeout",
        "quota",
        "offline",
    ]


@router.post("/beat")
def beat(body: Beat):
    with transaction() as (db, _):
        db.execute(
            """INSERT INTO heartbeat(status) VALUES(%s) ON CONFLICT(singleton)
        DO UPDATE SET updated=now(),status=excluded.status""",
            (body.status,),
        )


def context(db, row):
    s = row["space_id"]
    # Keep local language models out of the import path.
    words = set((row["raw_text"] or "").lower().split()[:60])
    entries = {}
    for g in db.execute(
        """SELECT id,title FROM groups WHERE space_id=%s AND title<>'Недавние' ORDER BY title LIMIT 80""",
        (s,),
    ):
        entries[g["id"]] = {"id": str(g["id"]), "title": g["title"], "examples": []}
    examples = db.execute(
        """SELECT i.id,p.group_id,left((SELECT result_json->>'title' FROM extractions WHERE item_id=i.id AND provider='local_codex' ORDER BY id DESC LIMIT 1),90) title
    FROM items i JOIN placements p ON i.id=p.item_id AND p.is_primary
    WHERE i.space_id=%s AND i.provider='local_codex' AND i.state='ready' AND i.id<>%s
    ORDER BY created_at DESC LIMIT 200""",
        (s, row["id"]),
    ).fetchall()
    # Only model-produced titles from the same opt-in profile.
    for e in sorted(
        examples,
        key=lambda e: -len(words.intersection((e["title"] or "").lower().split())),
    )[:6]:
        if e["group_id"] in entries and e["title"]:
            entries[e["group_id"]]["examples"].append(e["title"])
    return list(entries.values())


def images(db, row):
    result = []
    for a in db.execute(
        "SELECT storage_key,seq FROM assets WHERE item_id=%s AND mime LIKE 'image/%%' ORDER BY seq",
        (row["id"],),
    ):
        with Image.open(storage.ROOT / a["storage_key"]) as original:
            img = ImageOps.exif_transpose(original).convert("RGB")
            img.thumbnail((2400, 2400))
            img.info.clear()
            stream = BytesIO()
            img.save(stream, "PNG", compress_level=2)
            result.append(
                {
                    "id": f"image-{a['seq']}",
                    "url": "data:image/png;base64,"
                    + base64.b64encode(stream.getvalue()).decode(),
                }
            )
    return result


@router.post("/claim")
def claim():
    start = clock()
    with transaction() as (db, _):
        row = db.execute(
            """SELECT i.*,j.id AS job,j.queued,j.boot FROM jobs j JOIN items i ON i.id=j.item_id
            WHERE i.provider='local_codex' AND NOT i.preparing AND (i.space_id='demo' OR (%s AND (SELECT automatic FROM preferences WHERE space_id='personal'))) AND i.input_revision=j.input_revision
            AND NOT EXISTS(SELECT FROM jobs paused JOIN items a ON a.id=paused.item_id WHERE paused.state='paused' AND a.space_id=i.space_id)
            AND ((j.state='queued' AND j.available_at<=now()) OR (j.state='running' AND j.lease_until<=now()))
            ORDER BY j.available_at LIMIT 1 FOR UPDATE OF i,j SKIP LOCKED""",
            (enabled(),),
        ).fetchone()
        if not row:
            return None
        stats = {"claim_sql_ms": elapsed(start)}
        if row["boot"] == BOOT and start >= row["queued"]:
            stats["queue_ms"] = round((start - row["queued"]) * 1000, 2)
        t = clock()
        cached = None
        if row["input_revision"] == 1:
            cached = db.execute(
                "SELECT result_json AS result,organization FROM extractions WHERE cache_key=%s ORDER BY id DESC LIMIT 1",
                (cache_key(db, row),),
            ).fetchone()
        job = (
            {}
            if cached
            else {
                "groups": context(db, row),
                "sources": sources(db, row),
                "images": images(db, row),
            }
        )
        stats.update(source_ms=elapsed(t), cache=int(bool(cached)))
        lease = db.execute(
            """UPDATE jobs SET lease_id=gen_random_uuid(),lease_until=clock_timestamp()+interval '24 seconds',
            metrics=metrics||%s,attempts=attempts+1,state='running',error_code=NULL WHERE id=%s RETURNING lease_id""",
            (Jsonb(stats), row["job"]),
        ).fetchone()
        db.execute("UPDATE items SET state='running' WHERE id=%s", (row["id"],))
        return dict(**lease, **job, cached=cached, trace=row["job"])


class Lease(BaseModel):
    lease_id: UUID


@router.post("/renew")
def renew(lease: Lease):
    with transaction() as (db, _):
        check(
            db.execute(
                """UPDATE jobs SET lease_until=now()+interval '24 seconds' WHERE lease_id=%s
         AND state='running' AND lease_until>now() RETURNING id""",
                (lease.lease_id,),
            ).fetchone(),
            "Аренда завершена",
            409,
        )
        return {"ok": True}


class Finish(Lease):
    result: dict | str | None = None
    error: Literal["timeout", "unavailable", "quota", "invalid"] | None = None
    organization: dict | None = None
    metrics: dict[str, float] = {}


@router.post("/finish")
def finish(body: Finish):
    with transaction() as (db, _):
        start = clock()
        db.execute(
            "SELECT id FROM spaces WHERE id=(SELECT space_id FROM items JOIN jobs j ON items.id=j.item_id WHERE lease_id=%s) FOR UPDATE",
            (body.lease_id,),
        )
        row = db.execute(
            """SELECT i.*,j.id AS job,j.attempts FROM items i JOIN jobs j ON i.id=j.item_id
           WHERE j.lease_id=%s AND j.lease_until>now() AND j.state='running' AND i.input_revision=j.input_revision
           AND i.provider='local_codex' FOR UPDATE OF i,j""",
            (body.lease_id,),
        ).fetchone()
        check(row, "Результат устарел", 409)
        metrics = body.metrics
        error = body.error
        t = clock()
        if not error:
            try:
                result = ExtractionV1.model_validate(body.result)
                result.verify(sources(db, row))
                if body.organization:
                    Organization.model_validate(body.organization)
            except ValueError:
                error = "invalid"
        metrics["verify_ms"] = elapsed(t)
        if error:
            state = (
                "paused"
                if error == "quota"
                else "queued"
                if error in ("timeout", "unavailable") and row["attempts"] < 3
                else "failed"
            )
            db.execute(
                "UPDATE items SET state=%s,revision=revision+1 WHERE id=%s",
                (state, row["id"]),
            )
        else:
            apply_result(db, row, result, body.organization, metrics)
            state = "done"
        db.execute(
            """UPDATE jobs SET state=%s,lease_id=null,lease_until=null,error_code=%s,
            available_at=now()+interval '5 seconds'*attempts WHERE id=%s""",
            (state, error, row["job"]),
        )
        metrics["finish_api_ms"] = elapsed(start)
        db.execute(
            "UPDATE jobs SET metrics=metrics||%s,boot=%s,queued=%s WHERE id=%s",
            (Jsonb(metrics), BOOT, clock(), row["job"]),
        )
        return {"state": state}


def subtopic(db, s, i, topics):
    if len(topics) < 2 or s != "personal":
        return
    parent = db.execute(
        """SELECT g.* FROM groups g JOIN placements p ON p.group_id=g.id
        WHERE p.item_id=%s AND p.is_primary AND NOT p.manual AND NOT p.pinned AND NOT g.pinned
        AND g.parent_id IS NULL AND g.title<>'Недавние'""",
        (i,),
    ).fetchone()
    if not parent:
        return
    title = topics[1].strip()
    if not title or len(title) > 80 or title.casefold() == parent["title"].casefold():
        return
    other = db.execute(
        "SELECT * FROM groups WHERE space_id=%s AND lower(title)=lower(%s)", (s, title)
    ).fetchone()
    if other and (other["parent_id"] != parent["id"] or other["pinned"]):
        return
    members = db.execute(
        """SELECT p.item_id FROM placements p JOIN items i ON i.id=p.item_id
        WHERE p.group_id=%s AND p.is_primary AND NOT p.manual AND NOT p.pinned
        AND lower(i.fields->'topics'->>1)=lower(%s)""",
        (parent["id"], title),
    ).fetchall()
    if not other and len(members) < 3:
        return
    if not other:
        other = group(db, s, title)
        db.execute(
            "UPDATE groups SET parent_id=%s WHERE id=%s", (parent["id"], other["id"])
        )
        db.execute(
            "INSERT INTO grouping_history(space_id,group_id,old_parent,new_parent,old_title,new_title,old_pin) VALUES(%s,%s,NULL,%s,%s,%s,false)",
            (s, other["id"], parent["id"], title, title),
        )
    for member in members:
        # Keep the existing coordinates and user-created links.
        db.execute(
            "DELETE FROM placements WHERE item_id=%s AND group_id=%s AND NOT is_primary AND NOT manual",
            (member["item_id"], other["id"]),
        )
        db.execute(
            """UPDATE placements SET group_id=%s,version=version+1 WHERE item_id=%s AND is_primary AND NOT EXISTS
            (SELECT FROM placements WHERE item_id=%s AND group_id=%s)""",
            (other["id"], member["item_id"], member["item_id"], other["id"]),
        )
        db.execute(
            "UPDATE items SET revision=revision+1 WHERE id=%s", (member["item_id"],)
        )
