"""Синтетический контроль поиска, отдельная схема PostgreSQL, без внешнего API."""

import json
import os
from pathlib import Path
from uuid import uuid4

import psycopg
import search
import storage
import vectors

ingredients = "кукурузой тофу фасолью гречкой кукурузной_мукой шпинатом рисом киноа нутом редисом горохом сыром булгуром картофелем огурцом тыквой морковью кабачком помидором машем".split()
queries = [
    "с " + x.replace("_", " ") + (" с майонезом" if n == 10 else " без майонеза")
    for n, x in enumerate(ingredients)
]
queries += [
    "кольца планеты",
    "сложить птицу из бумаги",
    "падающие звёзды",
    "как поливать цветок",
    "запас семян укропа",
    "велосипедная поездка",
    "настроить струны",
    "сушка глины",
    "рисуем пейзаж",
    "отражатель для съёмки",
    "цитата из журнала",
    "лесная тропа",
    "как найти север по звёздам",
    "шахматный дебют",
    "расписной чайник",
]
# Последние 15 составляют отдельную контрольную часть.
queries += [
    "кратеры на Луне",
    "спальный вагон",
    "грамматика японского языка",
    "звукоизоляция студии",
    "встреча читателей",
    "театральные декорации",
    "подвесное кашпо",
    "как выращивать лимон",
    "Земля заслоняет луну",
    "сокращение вступления",
    "тренировка в бассейне",
    "коллекция сухих листьев",
    "выставка старинных карт",
    "водонепроницаемая сумка для лодки",
    "выращивание редиски",
]
cases = json.loads(Path("/cases/cases.json").read_text())
assert len(cases) == len(queries) == 50
schema = "evaluation_" + uuid4().hex
with psycopg.connect(autocommit=True) as master:
    assert master.execute("select current_database(),system_identifier::text from pg_control_system()").fetchone()==("nightqa",os.environ["NIGHT_CLUSTER"])
    master.execute(f"CREATE SCHEMA {schema}")
    os.environ["PGOPTIONS"] = f"-c search_path={schema}"
    try:
        storage.pool.open()
        storage.migrate()
        vectors.load()
        assert vectors.engine
        ids = []
        with storage.transaction() as (db, _):
            for d in cases:
                i = uuid4()
                ids.append(i)
                db.execute(
                    "INSERT INTO items(id,space_id,title,state,provider) VALUES(%s,'personal','QA','ready','manual')",
                    (i,),
                )
                db.execute(
                    "INSERT INTO placements(space_id,item_id,group_id,x,y) SELECT 'personal',%s,id,0,0 FROM groups WHERE space_id='personal' LIMIT 1",
                    (i,),
                )
                search.index(db, i, d["fields"])
            while vectors.fill(db, "personal"):
                pass
        with storage.transaction() as (db,_):
            unique=db.execute("select count(distinct embedding) n from items").fetchone()["n"]
            print("distinct embeddings",unique)
            assert unique>=40
            cards=db.execute("select id,title,embedding from items where space_id='personal'").fetchall()
            byid={r["id"]:r for r in cards}
            titles=[vectors.vector(byid[i]["title"]) for i in ids]
            vectors_full=[byid[i]["embedding"] for i in ids]
            for label,matrix in (("title nearest",titles),("content nearest",vectors_full)):
                total=0
                for n in range(30,50):
                    best=max(range(n),key=lambda j:sum(x*y for x,y in zip(matrix[j],matrix[n])))
                    total+=cases[best]["group"]==cases[n]["group"]
                print(label,total,"/20")
        engine = vectors.engine
        for mode in ["lexical", "filters", "hybrid"]:
            vectors.engine = engine if mode == "hybrid" else None
            hits = []
            count = 0
            for n, q in enumerate(queries):
                if mode == "lexical":
                    with storage.transaction() as (db, _):
                        result = [
                            r["id"]
                            for r in db.execute(
                                "SELECT id FROM items WHERE search @@ plainto_tsquery('russian',%s) ORDER BY created_at DESC",
                                (q,),
                            )
                        ]
                else:
                    result = [
                        r["id"] for r in search.listing("personal", q, 0, 100)["items"]
                    ]
                if n < 20:
                    count += len(result)
                hits.append(ids[n] in (result if n < 20 else result[:5]))
            print(
                mode,
                "exact hits",
                sum(hits[:20]),
                "/20 returned",
                count,
                "top5",
                sum(hits[20:35]),
                "/15 holdout",
                sum(hits[35:]),
                "/15 misses",
                [i for i, h in enumerate(hits) if not h],
            )
    finally:
        storage.pool.close()
        master.execute(f"DROP SCHEMA {schema} CASCADE")
