from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from layout import group, place, related
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field
from schema import Role, Strict
from search import index
from storage import check, transaction

router = APIRouter()


class EditedIngredient(Strict):
    name: str = Field(min_length=1, max_length=120)
    amount_text: str | None = None
    role: Role


class Changes(Strict):
    kind: Literal["note", "recipe"]
    title: str = Field(min_length=1, max_length=250)
    composition: Literal["unknown", "partial", "complete"]
    ingredients: list[EditedIngredient]
    minutes: int | None = Field(ge=0, le=99999)


class Correction(BaseModel):
    field_path: Literal[
        "kind", "title", "ingredients", "composition", "minutes", "group", "collections"
    ]
    value: object


class Edits(BaseModel):
    revision: int
    corrections: list[Correction] = Field(min_length=1, max_length=7)


@router.patch("/items/{i}")
def edit(i: UUID, body: Edits, request: Request):
    with transaction() as (db, _):
        db.execute(
            "SELECT id FROM spaces WHERE id=(SELECT space_id FROM items WHERE id=%s) FOR UPDATE",
            (i,),
        )
        row = db.execute("SELECT * FROM items WHERE id=%s FOR UPDATE", (i,)).fetchone()
        check(row, "Материал удалён", 404)
        check(
            row["revision"] == body.revision,
            {
                "revision": row["revision"],
                "message": "Карточка изменилась. Откройте её заново",
            },
            409,
        )
        s = row["space_id"]
        updates = {c.field_path: c.value for c in body.corrections}
        if "group" in updates:
            name = updates.pop("group")
            check(isinstance(name, str), "Проверьте группу")
            place(db, s, i, group(db, s, name), True)
        if "collections" in updates:
            names = updates.pop("collections")
            check(
                isinstance(names, list)
                and len(names) <= 20
                and all(isinstance(n, str) for n in names),
                "Проверьте подборки",
            )
            db.execute(
                "DELETE FROM placements WHERE item_id=%s AND NOT is_primary", (i,)
            )
            for name in names:
                related(db, s, i, group(db, s, name)["id"], True)
        fields = {
            "title": row["title"],
            "kind": row["kind"],
            "composition": "unknown",
            "ingredients": [],
            "minutes": None,
        }
        fields.update(row["fields"])
        if updates.get("kind") == "note":
            updates.update(ingredients=[], composition="unknown", minutes=None)
        current = {**fields, **updates}
        try:
            parsed = Changes.model_validate(
                {k: current[k] for k in Changes.model_fields if k != "ingredients"}
                | {"ingredients": updates.get("ingredients", [])}
            )
            check(
                parsed.kind == "recipe"
                or not (
                    current["ingredients"]
                    or current["minutes"] is not None
                    or current["composition"] != "unknown"
                ),
                "Сначала выберите тип «Рецепт»",
            )
        except ValueError:
            check(False, "Проверьте название, время и состав")
        for k in updates:
            value = parsed.model_dump()[k]
            db.execute(
                """INSERT INTO corrections(item_id,field_path,value_json,revision,author_id) VALUES(%s,%s,%s,%s,%s)
               ON CONFLICT(item_id,field_path) DO UPDATE SET value_json=excluded.value_json,revision=excluded.revision,author_id=excluded.author_id""",
                (i, k, Jsonb(value), body.revision + 1, request.state.account["id"]),
            )
        index(db, i, fields)
        return {"revision": body.revision + 1}


class Folder(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    parent: UUID | None = None
    pinned: bool = False
    version: int


def revise(db, s, g, title, parent, pinned):
    title = title.strip()
    check(
        title and g["title"] != "Недавние" and title != "Недавние",
        "Системная группа недоступна",
    )
    check(
        db.execute(
            "SELECT id FROM groups WHERE space_id=%s AND lower(title)=lower(%s) AND id<>%s",
            (s, title, g["id"]),
        ).fetchone()
        is None,
        "Уже есть группа с таким названием",
        409,
    )
    if parent:
        seen = {g["id"]}
        node = parent
        while node:
            check(node not in seen, "Нельзя вложить группу саму в себя")
            seen.add(node)
            row = db.execute(
                "SELECT parent_id FROM groups WHERE space_id=%s AND id=%s AND title<>'Недавние'",
                (s, node),
            ).fetchone()
            check(row, "Группа не найдена", 404)
            node = row["parent_id"]
    db.execute(
        "UPDATE groups SET title=%s,parent_id=%s,pinned=%s,version=version+1 WHERE id=%s",
        (title, parent, pinned, g["id"]),
    )
    db.execute(
        "UPDATE items SET revision=revision+1 WHERE id IN (SELECT item_id FROM placements WHERE group_id=%s)",
        (g["id"],),
    )


@router.patch("/spaces/{s}/groups/{gid}")
def change_group(s: str, gid: UUID, body: Folder):
    with transaction() as (db, _):
        db.execute("SELECT FROM spaces WHERE id=%s FOR UPDATE", (s,))
        g = db.execute(
            "SELECT * FROM groups WHERE id=%s AND space_id=%s", (gid, s)
        ).fetchone()
        check(g, "Группа не найдена", 404)
        check(g["version"] == body.version, "Группа изменилась. Обновите список", 409)
        revise(db, s, g, body.title, body.parent, body.pinned)
        db.execute(
            "INSERT INTO grouping_history(space_id,group_id,old_parent,new_parent,old_title,new_title,old_pin) VALUES(%s,%s,%s,%s,%s,%s,%s)",
            (
                s,
                gid,
                g["parent_id"],
                body.parent,
                g["title"],
                body.title.strip(),
                g["pinned"],
            ),
        )
    return {"ok": True}


@router.post("/spaces/{s}/groups/{gid}/undo")
def undo_group(s: str, gid: UUID):
    with transaction() as (db, _):
        db.execute("SELECT FROM spaces WHERE id=%s FOR UPDATE", (s,))
        change = db.execute(
            "SELECT * FROM grouping_history WHERE space_id=%s AND group_id=%s AND NOT undone ORDER BY id DESC LIMIT 1",
            (s, gid),
        ).fetchone()
        check(change, "Нет изменений для отмены", 409)
        g = db.execute(
            "SELECT * FROM groups WHERE id=%s AND space_id=%s", (gid, s)
        ).fetchone()
        check(
            g["title"] == change["new_title"]
            and g["parent_id"] == change["new_parent"],
            "Группа изменилась",
            409,
        )
        revise(db, s, g, change["old_title"], change["old_parent"], change["old_pin"])
        db.execute(
            "UPDATE grouping_history SET undone=true WHERE id=%s", (change["id"],)
        )
    return {"ok": True}
