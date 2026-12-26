"""Produce two blinded classification inputs from a rollback-only transaction."""

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import organize
import storage
from psycopg.types.json import Jsonb

assert os.environ["NIGHT_QA"] == "1"


class Rollback(Exception):
    pass


topics = [
    "Архитектура",
    "Ботаника",
    "Вязание",
    "Гитара",
    "Дизайн",
    "Зоология",
    "История",
    "Керамика",
    "Литература",
    "Математика",
    "Робототехника",
    "Садоводство",
    "Туризм",
    "Фотография",
    "Химия",
    "Чертежи",
    "Шахматы",
    "Электроника",
    "Ювелирка",
    "Яхтинг",
    "Энтомология",
    "Языки",
    "Экология",
    "Экономика",
    "Энергетика",
]
fresh = ["Метеорология", "Каллиграфия", "Бег", "Кинология", "Офтальмология"]
storage.pool.open()


def make(db):
    assert db.execute(
        "SELECT current_database() name,system_identifier::text id FROM pg_control_system()"
    ).fetchone() == {"name": "nightqa", "id": os.environ["NIGHT_CLUSTER"]}
    # Demo items belong to another space. Use an ephemeral isolated catalog.
    assert not db.execute(
        "select 1 from items where space_id='personal' limit 1"
    ).fetchone()
    db.execute("DELETE FROM groups WHERE space_id='personal' AND title<>'Недавние'")
    gids = {}
    for i, t in enumerate(topics + ["Проект " + str(n) for n in range(84)]):
        name = t if i < 20 or i >= 25 else "Раздел " + str(i)
        gid = db.execute(
            "INSERT INTO groups(space_id,title,x,y) VALUES('personal',%s,%s,0) RETURNING id",
            (
                name,
                i * 300,
            ),
        ).fetchone()["id"]
        gids[str(gid)] = name
    ids = list(gids)
    for i in [*range(20, 25), *range(100, 305)]:
        k = i if 20 <= i < 25 else 25 + i % 84
        title = topics[k] if k < 25 else "Схема узора"
        item = db.execute(
            """INSERT INTO items(space_id,title,provider,state,search,created_at)
        VALUES('personal',%s,'local_codex','ready',to_tsvector('russian',%s),clock_timestamp()) RETURNING id""",
            (title, title),
        ).fetchone()["id"]
        db.execute(
            """INSERT INTO placements(space_id,item_id,group_id,x,y) VALUES('personal',%s,%s,0,0)""",
            (item, ids[k]),
        )
        db.execute(
            """INSERT INTO extractions(item_id,input_revision,schema_version,provider,model,result_json) VALUES(%s,1,1,'local_codex','synthetic',%s)""",
            (item, Jsonb({"title": title, "topics": [title]})),
        )
    # Explicit time ordering even though all seeds share one transaction.
    old = [
        str(r["id"])
        for r in db.execute(
            "SELECT id FROM groups WHERE space_id='personal' AND title<>'Недавние' ORDER BY title LIMIT 80"
        )
    ]
    recent = db.execute("""SELECT p.group_id, e.result_json->>'title' title FROM items i
        JOIN placements p ON i.id=p.item_id AND p.is_primary JOIN extractions e ON i.id=e.item_id
        WHERE i.space_id='personal' AND i.provider='local_codex' AND i.state='ready'
        ORDER BY i.created_at DESC LIMIT 200""").fetchall()
    assert len(recent) == 200 and all(r["title"] == "Схема узора" for r in recent)
    choices = (
        json.loads(Path("/tmp/m4-decisions.json").read_text())["pre"]["cases"]
        if "--score" in sys.argv
        else []
    )
    cases = []
    for i, topic in enumerate(topics + fresh):
        image = i in range(10, 20)
        text = topic + " — заметки практикума"
        row = {
            "id": "00000000-0000-0000-0000-000000000000",
            "space_id": "personal",
            "raw_text": None if image else text,
        }
        if image:
            row["title"] = "Снимок"
        before = organize.context(db, row)
        old_catalog = {gids[k]: [] for k in old}
        for e in recent[:6]:
            if (topic_name := gids[str(e["group_id"])]) in old_catalog:
                old_catalog[topic_name].append(e["title"])
        if choices:
            answer = choices[i]
            assert answer["topic"] == topic
            result = SimpleNamespace(
                title=answer["title"],
                summary=answer["summary"],
                topics=answer["topics"],
            )
            mapped = {k: {"id": k, "title": v} for k, v in gids.items()}
            key = next(
                (
                    k
                    for k, v in gids.items()
                    if answer["valid"] and v == answer["model"]
                ),
                None,
            )
            resolved = organize.suggest(
                db,
                row,
                result,
                SimpleNamespace(
                    proposal_title=answer["proposal"], primary_group_id=key
                ),
                mapped,
            )
            expected = gids[ids[i]] if i < 25 else None
            name = resolved and resolved["title"]
            cases.append(
                {
                    "topic": topic,
                    "expected": expected,
                    "matched": name,
                    "correct": name == expected,
                }
            )
            continue
        after = organize.rank(db, row, text)

        def pack(groups):
            return {gids[x["id"]]: x["examples"] for x in groups[:80]}

        hit = ids[i] if i < 25 else None
        cases.append(
            {
                "topic": topic,
                "expected": gids.get(hit),
                "image": image,
                "old": old_catalog,
                "pre": pack(before),
                "post": pack(after),
                "score": after[0]["score"],
            }
        )
    print(json.dumps(cases, ensure_ascii=False))


try:
    with storage.transaction() as (db, _):
        make(db)
        raise Rollback
except Rollback:
    pass
finally:
    storage.pool.close()
