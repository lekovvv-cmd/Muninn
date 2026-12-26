import re
from collections import defaultdict
from contextlib import nullcontext
from datetime import date
from functools import lru_cache
from threading import BoundedSemaphore
from time import perf_counter
from uuid import UUID

import snowballstemmer
import vectors
from fastapi import APIRouter, Query, Response
from psycopg.types.json import Jsonb
from pydantic_core import to_json
from storage import check, transaction

router = APIRouter()
_model_slots = BoundedSemaphore(2)
WORDS = [
    "кукуруза",
    "майонез",
    "яйцо",
    "яйца",
    "йогурт",
    "фасоль",
    "нут",
    "сметана",
    "молоко",
    "сыр",
    "мука",
    "масло",
    "крахмал",
    "курица",
    "горох",
    "помидор",
    "банан",
    "лук",
    "огурец",
    "перец",
    "рис",
    "соль",
    "сахар",
    "чеснок",
    "зелень",
    "картофель",
]
ALIASES = {
    "яйца": "яйцо",
    "яиц": "яйцо",
    "яйцами": "яйцо",
    "томат": "помидор",
    "томаты": "помидор",
    "картошка": "картофель",
    "курицей": "курица",
    "курой": "курица",
    "маянез": "майонез",
    "кукурузой": "кукуруза",
    "кукурузою": "кукуруза",
    "фасолью": "фасоль",
    "нутом": "нут",
    "майонеза": "майонез",
    "кукурузы": "кукуруза",
    "консервированная кукуруза": "кукуруза",
    "кукуруза консервированная": "кукуруза",
}


@lru_cache(maxsize=4096)
def canonical(text):
    text = text.lower().strip().replace("ё", "е")
    return " ".join(
        snowballstemmer.stemmer("russian").stemWords(ALIASES.get(text, text).split())
    )


def index(db, i, fields):
    corrections = db.execute(
        "SELECT field_path,value_json FROM corrections WHERE item_id=%s", (i,)
    ).fetchall()
    for c in corrections:
        fields[c["field_path"]] = c["value_json"]
    if any(c["field_path"] == "minutes" for c in corrections):
        fields["minutes_evidence_id"] = None
    if fields["kind"] == "note":
        fields.update(ingredients=[], steps=[], minutes=None, composition="unknown")
    db.execute("DELETE FROM ingredients WHERE item_id=%s", (i,))
    words = [fields["title"], fields.get("summary") or "", *fields.get("topics", [])]
    for ing in fields.get("ingredients") or ():
        db.execute(
            "INSERT INTO ingredients VALUES(%s,%s,%s,%s,%s,%s)",
            (
                i,
                canonical(ing["name"]),
                ing["name"],
                ing["role"],
                ing.get("amount_text"),
                ing.get("evidence_id"),
            ),
        )
        words.append(ing["name"])
    if fields["kind"] == "note":
        words.extend(e["text"] for e in fields.get("evidence", []))
    words.extend(step["text"] for step in fields.get("steps", []))
    db.execute(
        """UPDATE items SET embedding=NULL,fields=%s,kind=%s,title=%s,revision=revision+1,
      search=to_tsvector('russian',concat_ws(' ',raw_text,source_url,%s::text)) WHERE id=%s""",
        (Jsonb(fields), fields["kind"], fields["title"], " ".join(words), i),
    )


def parse(q, known):
    filters = []

    def time(m):
        filters.append(("time", int(m[1]), m[0]))
        return " "

    rest = re.sub(
        r"\bдо\s+(\d{1,6})\s*мин(?:ут[ыау]?)?\b", time, q, flags=re.IGNORECASE
    )
    tokens = rest.split()
    free = []
    while tokens:
        part = tokens.pop(0)
        if part.lower() in ("с", "со", "без"):
            for n in range(min(4, len(tokens)), 0, -1):
                key = canonical(" ".join(tokens[:n]))
                if key not in known and n <= 2:
                    key = similar(key, known)
                if key in known:
                    filters.append(
                        (
                            "without" if part.lower() == "без" else "with",
                            key,
                            " ".join([part, *tokens[:n]]),
                        )
                    )
                    del tokens[:n]
                    break
            else:
                if part.lower() == "без" and tokens:
                    token = tokens.pop(0)
                    filters.append(("without", canonical(token), part + " " + token))
                else:
                    free.append(part)
        else:
            free.append(part)
    return filters, " ".join(free)


def match(fields, filters):
    roles = defaultdict(set)
    for ing in fields.get("ingredients") or ():
        roles[canonical(ing["name"])].add(ing["role"])
    group = "Точные совпадения"
    reasons = []
    for op, k, label in filters:
        if fields.get("kind") != "recipe":
            return None
        r = roles[k]
        reason = label
        if op == "time":
            if fields.get("minutes") is None or fields["minutes"] > k:
                return None
            reason = str(fields["minutes"]) + " мин"
        elif op == "with":
            if "included" in r:
                if r.intersection({"excluded", "alternative", "uncertain"}):
                    group = "Состав неполный"
            elif "optional" in r:
                group = "По желанию"
            elif "uncertain" in r:
                group = "Состав неполный"
            else:
                return None
        else:
            if "included" in r:
                return None
            if r.intersection({"uncertain", "alternative", "optional"}) or (
                "excluded" not in r and fields.get("composition") != "complete"
            ):
                if group != "По желанию":
                    group = "Состав неполный"
                reason = label + " — нужно проверить"
            elif "excluded" not in r:
                reason = label + " — нет в полном списке"
            else:
                reason = label + " — указано явно"
        reasons.append(reason)
    return group, reasons


SELECT = """SELECT i.id,i.state,i.origin_info,i.preparing,(SELECT error_code FROM jobs j WHERE j.item_id=i.id AND j.input_revision=i.input_revision) error_code,i.kind,i.title,i.revision,i.provider,left(i.raw_text,400) excerpt,
    i.fields->'minutes' AS minutes,i.fields->'ingredients' AS ingredients,i.fields->>'composition' composition,
    p.x,p.y,p.group_id,p.pinned,p.version,g.title AS group_title,
    coalesce(i.cover_id,(SELECT a.id FROM assets a WHERE a.item_id=i.id AND a.cover_score IS NULL AND a.mime LIKE 'image/%%' ORDER BY seq LIMIT 1)) cover,
    (SELECT a.aspect FROM assets a WHERE a.id=i.cover_id) aspect,
    split_part(i.source_url,'/',3) site,
    EXISTS(SELECT FROM assets a WHERE a.item_id=i.id AND a.mime LIKE 'video/%%') video,
    ARRAY(SELECT group_id FROM placements r WHERE r.item_id=i.id AND NOT r.is_primary) related,
    ARRAY(SELECT group_id FROM placements r WHERE r.item_id=i.id AND NOT r.is_primary AND r.manual) manual_links
    FROM items i JOIN placements p ON i.id=p.item_id AND p.is_primary JOIN groups g ON g.id=p.group_id
    WHERE i.space_id=%s """


# One read-only entry per built-in space. PostgreSQL snapshots change on
# committed writes, including edits from another session or the worker.
# Never reuse this data in transactions that have made their own writes.
_group_cache = {}


def groups(db, s):
    key = None
    if s in {"personal", "shared", "demo"}:
        snapshot = db.execute("""SELECT current_schema() AS namespace, pg_current_snapshot()::text AS version
            WHERE pg_current_xact_id_if_assigned() IS NULL""").fetchone()
        if snapshot:
            key = (db.info.dbname, snapshot["namespace"], snapshot["version"])
            prev = _group_cache.get(s)
            if prev and prev[0] == key:
                return prev[1]
    result = db.execute(
        """SELECT g.*,(array_agg(i.cover_id) FILTER(WHERE p.is_primary AND i.cover_id IS NOT NULL))[1:3] AS samples,count(p.item_id) AS count,count(p.item_id) FILTER (WHERE p.is_primary) AS main_count,
        min(p.x) FILTER(WHERE p.is_primary) AS x0,min(p.y) FILTER(WHERE p.is_primary) AS y0,max(p.x) FILTER(WHERE p.is_primary) AS x1,max(p.y) FILTER(WHERE p.is_primary) AS y1 FROM groups g LEFT JOIN placements p ON p.group_id=g.id LEFT JOIN items i ON i.id=p.item_id AND i.space_id=g.space_id AND i.cover_id IS NOT NULL
        WHERE g.space_id=%s GROUP BY g.id ORDER BY g.title""",
        (s,),
    ).fetchall()
    if key:
        _group_cache[s] = (key, result)
    return result


def metadata(q):
    result = []

    def extract(m):
        key = m[1].lower()
        value = m[2].strip('"')
        if key in ("от", "до"):
            try:
                value = date.fromisoformat(value)
            except ValueError:
                check(False, "Укажите дату в формате ГГГГ-ММ-ДД")
        result.append((key, value, m[0]))
        return " "

    rest = re.sub(
        r'(?<!\S)(источник|автор|от|до):("[^"]+"|\S+)', extract, q, flags=re.IGNORECASE
    )
    return result, rest.strip()


def similar(key, known):
    if len(key) < 5:
        return None
    choices = []
    for word in known:
        if (
            len(word) < 5
            or len(word.split()) != len(key.split())
            or abs(len(word) - len(key)) > 1
        ):
            continue
        a, b = sorted([key, word], key=len)
        if len(a) == len(b):
            near = sum(x != y for x, y in zip(a, b)) == 1
        else:
            near = any(a == b[:i] + b[i + 1 :] for i in range(len(b)))
        if near:
            choices.append(word)
    return choices[0] if len(choices) == 1 else None


def clauses(filters, extra):
    conditions = []
    params = []
    if filters:
        conditions.append("i.kind='recipe'")
    for op, k, _ in filters:
        if op == "time":
            conditions.append("(i.fields->>'minutes')::int<=%s")
        elif op == "with":
            conditions.append(
                "EXISTS(SELECT FROM ingredients z WHERE z.item_id=i.id AND z.canonical_id=%s AND z.role IN ('included','optional','uncertain'))"
            )
        else:
            conditions.append(
                "NOT EXISTS(SELECT FROM ingredients z WHERE z.item_id=i.id AND z.canonical_id=%s AND z.role='included')"
            )
        params.append(k)
    for op, k, _ in extra:
        if op == "автор":
            conditions.append(
                "lower(coalesce((select name from devices where id::text=i.author_id and space_id=i.space_id),case when i.author_id='local' then 'Владелец' else i.author_id end))=lower(%s)"
            )
            params.append(k)
        elif op == "источник":
            kind = k.lower()
            if kind in ("видео", "фото", "снимок"):
                conditions.append(
                    "EXISTS(SELECT FROM assets a WHERE a.item_id=i.id AND a.seq=1 AND split_part(a.mime,'/',1)=%s)"
                )
                params.append("video" if kind == "видео" else "image")
            elif kind == "ссылка":
                conditions.append("i.source_url IS NOT NULL")
            elif kind == "текст":
                conditions.append(
                    "i.source_url IS NULL AND i.raw_text IS NOT NULL AND NOT EXISTS(SELECT FROM assets a WHERE a.item_id=i.id)"
                )
            else:
                conditions.append(
                    "strpos(lower(split_part(i.source_url,'/',3)),lower(%s))>0"
                )
                params.append(k)
        else:
            conditions.append(
                "i.created_at >= %s::date"
                if op == "от"
                else "i.created_at < %s::date+1"
            )
            params.append(k)
    return ((" AND " + " AND ".join(conditions)) if conditions else ""), params


@router.get("/spaces/{s}/items")
def listing(
    s: str,
    q: str = Query("", max_length=500),
    cursor: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    group: UUID | None = None,
    semantic: bool = True,
    response: Response = None,
    viewport: str | None = None,
    include_groups: bool = True,
):
    begin = perf_counter()
    # Reserve connections for local operations while the model is cold.
    guard = (
        _model_slots
        if semantic and q and s == "personal" and vectors.engine
        else nullcontext()
    )
    with guard, transaction() as (db, _):
        acquired = perf_counter()
        extra, free = metadata(q)
        filters = []
        if re.search(r"(?:^|\s)(?:с|со|без|до)\s", free, re.IGNORECASE):
            known = {
                canonical(w)
                for w in WORDS
                + ["кукурузная мука", "кукурузное масло", "кукурузный крахмал"]
            }
            known.update(
                r["canonical_id"]
                for r in db.execute(
                    "SELECT DISTINCT canonical_id FROM ingredients JOIN items i ON item_id=i.id WHERE space_id=%s",
                    (s,),
                )
            )
            filters, free = parse(free, known)
        where, args = clauses(filters, extra)
        if group:
            where += " AND EXISTS(SELECT FROM placements r WHERE r.item_id=i.id AND r.group_id IN (WITH RECURSIVE tree AS (SELECT id FROM groups WHERE id=%s AND space_id=%s UNION SELECT g.id FROM groups g JOIN tree t ON t.id=g.parent_id) SELECT id FROM tree))"
            args.extend([group, s])
        if viewport:
            try:
                l, t, r, b = map(float, viewport.split(","))
                check(l < r and t < b, "Проверьте границы")
            except ValueError:
                check(False, "Нужны четыре координаты")
            where += " AND p.x BETWEEN %s AND %s AND p.y BETWEEN %s AND %s"
            args.extend([l - 256, r, t - 260, b])
        scores = (
            vectors.rank(db, s, free) if semantic and free and s == "personal" else {}
        )
        threshold = max(0.48, max(scores.values(), default=0) - 0.12)
        ranked = [
            i for i, v in sorted(scores.items(), key=lambda x: -x[1]) if v >= threshold
        ]
        model_done = perf_counter()
        order = "i.created_at DESC,i.id"
        params = [s, *args]
        sql = SELECT
        sorting = []
        if free:
            escaped = (
                free.lower().replace("!", "!!").replace("%", "!%").replace("_", "!_")
            )
            like = "%" + escaped + "%"
            lex = "(i.search @@ plainto_tsquery('russian',%s) OR lower(i.title) LIKE %s ESCAPE '!')"
        counts = {}
        if ranked:
            # One binary array, one scan of matching IDs, then hydrate only the requested page.
            candidates = (
                """WITH candidates AS MATERIALIZED (
                SELECT i.id,p.group_id,i.created_at,lower(i.title)=lower(%s) AS exact,
                """
                + lex
                + """ AS lexical,sr.position
                FROM items i JOIN placements p ON i.id=p.item_id AND p.is_primary
                LEFT JOIN unnest(%b::uuid[]) WITH ORDINALITY AS sr(id,position) ON sr.id=i.id
                WHERE i.space_id=%s"""
                + where
                + " AND (sr.position IS NOT NULL OR "
                + lex
                + "))"
            )
            params = [free, free, like, ranked, s, *args, free, like]
            order = "lexical DESC NULLS LAST,exact DESC,position,created_at DESC,id"
            page = (
                ", page AS (SELECT * FROM candidates ORDER BY "
                + order
                + " LIMIT %s OFFSET %s) "
            )
            totals = """(SELECT count(*) FROM candidates) AS full_count,
                 (SELECT jsonb_object_agg(group_id,n) FROM
                   (SELECT group_id,count(*) n FROM candidates GROUP BY group_id) t) AS counts,"""
            sql = SELECT.replace(
                "SELECT i.id,", "SELECT " + totals + " page.lexical,i.id,"
            ).replace("WHERE i.space_id=%s", "JOIN page ON page.id=i.id")
            sql += " ORDER BY page.lexical DESC NULLS LAST,page.exact DESC,page.position,page.created_at DESC,page.id"
            part = db.execute(
                candidates + page + sql, (*params, limit, cursor)
            ).fetchall()
            if part:
                total = part[0]["full_count"]
                counts = part[0]["counts"] or {}
                for row in part:
                    row.pop("counts")
            elif cursor:
                total = db.execute(
                    candidates + " SELECT count(*) n FROM candidates", params
                ).fetchone()["n"]
            else:
                total = 0
        else:
            if free:
                where += " AND " + lex
                params.extend([free, like])
                sql = sql.replace("SELECT i.id,", "SELECT true AS lexical,i.id,")
                order = "(lower(i.title)=lower(%s)) DESC," + order
                sorting.append(free)
            if where:
                sql = sql.replace("SELECT ", "SELECT count(*) OVER() AS full_count,", 1)
            sql += where + " ORDER BY " + order + " LIMIT %s OFFSET %s"
            part = db.execute(sql, (*params, *sorting, limit, cursor)).fetchall()
            base = (
                " FROM items i JOIN placements p ON i.id=p.item_id AND p.is_primary WHERE i.space_id=%s"
                + where
            )
            if not where:
                total = db.execute(
                    "SELECT count(*) n FROM items WHERE space_id=%s", (s,)
                ).fetchone()["n"]
            elif part:
                total = part[0]["full_count"]
            elif cursor:
                total = db.execute("SELECT count(*) n" + base, params).fetchone()["n"]
            else:
                total = 0
            if where and not viewport and not cursor and total > len(part):
                counts = {
                    str(r["group_id"]): r["n"]
                    for r in db.execute(
                        "SELECT p.group_id,count(*) n" + base + " GROUP BY p.group_id",
                        params,
                    )
                }
        allgroups = groups(db, s) if include_groups else []
        fetched = perf_counter()
        for row in part:
            row.pop("full_count", None)
            row["bucket"], row["reasons"] = match(row, filters)
            row["reasons"].extend(f[2] for f in extra)
            if free:
                row["reasons"].append(
                    "В тексте или названии — " + free
                    if row.pop("lexical")
                    else "Близко по смыслу"
                )
        result = {
            "items": part,
            "groups": allgroups,
            "group_matches": counts,
            "filters": [x[2] for x in filters + extra] + ([free] if free else []),
            "total": total,
            "next_cursor": cursor + limit if cursor + limit < total else None,
            "buckets": {
                b: [r["id"] for r in part if r["bucket"] == b]
                for b in {r["bucket"] for r in part}
            },
            "semantic_possible": bool(free and s == "personal" and vectors.engine),
        }
        if response is not None:
            encoding = perf_counter()
            body = to_json(result)
            response.headers["Server-Timing"] = (
                f"pool;dur={(acquired - begin) * 1000:.2f}, parse_model;dur={(model_done - acquired) * 1000:.2f}, sql;dur={(fetched - model_done) * 1000:.2f}, filter;dur={(encoding - fetched) * 1000:.2f}, encode;dur={(perf_counter() - encoding) * 1000:.2f}"
            )
            return Response(
                body,
                media_type="application/json",
                headers={"Server-Timing": response.headers["Server-Timing"]},
            )
        return result


@router.get("/spaces/{s}/map")
def scene(s: str, bounds: str | None = None, zoom: float = Query(1, gt=0)):
    sql = SELECT
    args = [s]
    if bounds:
        try:
            l, t, r, b = map(float, bounds.split(","))
            check(l < r and t < b, "Проверьте границы")
        except ValueError:
            check(False, "Нужны четыре координаты")
        sql += " AND p.x BETWEEN %s AND %s AND p.y BETWEEN %s AND %s"
        args.extend([l - 256, r, t - 260, b])
    with transaction() as (db, _):
        return {
            "items": []
            if zoom < 0.35
            else db.execute(
                sql + " ORDER BY i.created_at DESC,i.id LIMIT 300", args
            ).fetchall(),
            "groups": groups(db, s),
            "zoom": zoom,
        }
