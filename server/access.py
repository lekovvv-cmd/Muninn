"""Владелец работает на локальном порту. На гостевом всегда нужна отдельная сессия."""

import asyncio
import os
import secrets
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    Depends,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool
from storage import check, digest, transaction

router = APIRouter()
origin = os.environ.get("GUEST_ORIGIN", "").rstrip("/")
if origin and (not origin.startswith("https://") or not urlsplit(origin).hostname):
    raise RuntimeError("Для подключения с телефона требуется HTTPS")
cookie = "muninn_device"
owner = {"id": "local", "role": "owner", "space_id": "personal", "name": "Владелец"}
connections = {}


def remote(conn):
    return conn.scope["server"][1] == 8081


def acceptable(conn):
    referer = conn.headers.get("origin")
    return referer == str(conn.base_url).rstrip("/").replace(
        "ws://", "http://"
    ).replace("wss://", "https://") or bool(
        remote(conn) and origin and referer == origin
    )


def identify(conn):
    if not remote(conn):
        return owner
    token = conn.cookies.get(cookie)
    if not token:
        return None
    with transaction() as (db, _):
        return db.execute(
            "SELECT id::text,name,role,space_id FROM devices WHERE session_hash=%s AND expires>now()",
            (digest(token.encode()),),
        ).fetchone()


def guard(request: Request):
    route = request.scope["path"]
    if route in ("/api/v1/session", "/api/v1/join", "/api/v1/health"):
        return
    params = request.path_params
    space = params.get("s")
    user = identify(request)
    check(user, "Нет доступа. Получите новое приглашение", 403)
    expected = request.headers.get("x-muninn-device")
    check(
        not expected or expected == user["id"],
        "Сменился аккаунт. Черновик остался на устройстве.",
        403,
    )
    request.state.account = user
    if user["role"] != "owner":
        check(
            route.startswith(("/api/v1/items/", "/api/v1/assets/", "/api/v1/spaces/")),
            "Недоступно",
            403,
        )
        if request.method not in ("GET", "HEAD"):
            check(user["role"] != "viewer", "Доступ только для чтения", 403)
    if not space and ("i" in params or "a" in params):
        try:
            i = UUID(params.get("i") or params["a"])
        except ValueError:
            check(False, "Неизвестная карточка", 404)
        with transaction() as (db, _):
            scoped = db.execute(
                "SELECT space_id FROM items WHERE id=%s"
                if "i" in params
                else "SELECT space_id FROM items JOIN assets ON items.id=item_id WHERE assets.id=%s",
                (i,),
            ).fetchone()
            check(scoped, "Материал удалён", 404)
            space = scoped["space_id"]
    check(user["role"] == "owner" or space == user["space_id"], "Нет доступа", 403)
    request.state.space = space


@router.get("/session")
def session(request: Request):
    user = identify(request)
    if not user:
        return {"role": "unpaired"}
    if user["role"] in ("phone", "owner"):
        with transaction() as (db, _):
            user = {
                **user,
                "automatic": db.execute(
                    "SELECT automatic FROM preferences WHERE space_id='personal'"
                ).fetchone()["automatic"]
                and os.getenv("MUNINN_PROFILE") == "local_codex",
            }
    if user["role"] == "owner":
        guest = origin or f"http://127.0.0.1:{int(request.url.port or 8080) + 1}"
        return {**user, "guest": guest}
    return user


class Invite(BaseModel):
    role: Literal["viewer", "editor", "phone"]
    name: str = Field(min_length=1, max_length=42)


@router.post("/invites", dependencies=[Depends(guard)])
def invite(body: Invite):
    check(body.name.strip(), "Укажите имя")
    code = secrets.token_urlsafe(24)
    with transaction() as (db, _):
        db.execute(
            """INSERT INTO devices(name,role,space_id,invitation) VALUES(%s,%s,%s,%s)""",
            (
                body.name.strip(),
                body.role,
                "personal" if body.role == "phone" else "shared",
                digest(code.encode()),
            ),
        )
    return {"code": code}


@router.get("/invites", dependencies=[Depends(guard)])
def devices():
    with transaction() as (db, _):
        return db.execute(
            "SELECT id,name,role,paired,expires FROM devices WHERE expires>now() ORDER BY name"
        ).fetchall()


class Code(BaseModel):
    code: str = Field(min_length=24, max_length=128)


@router.post("/join")
def join(body: Code, request: Request, response: Response):
    check(remote(request), "Откройте гостевой адрес", 403)
    key = secrets.token_urlsafe(32)
    with transaction() as (db, _):
        row = db.execute(
            """UPDATE devices SET session_hash=%s,invitation=NULL,paired=now(),expires=now()+interval '90 days'
            WHERE invitation=%s AND expires>now() RETURNING role,space_id""",
            (digest(key.encode()), digest(body.code.encode())),
        ).fetchone()
        check(row, "Ссылка использована или срок действия истёк", 403)
    response.set_cookie(
        cookie,
        key,
        max_age=90 * 86400,
        httponly=True,
        secure=bool(origin),
        samesite="strict",
        path="/api/v1",
    )
    return row


@router.delete("/invites/{device}", dependencies=[Depends(guard)])
async def revoke(device: UUID):
    def remove():
        with transaction() as (db, _):
            db.execute("DELETE FROM devices WHERE id=%s", (device,))

    await run_in_threadpool(remove)
    for ws, (user, _) in list(connections.items()):
        if user["id"] == str(device):
            connections.pop(ws, None)
            try:
                await ws.close(code=4403)
            except (RuntimeError, WebSocketDisconnect, OSError):
                pass
    return {"deleted": True}


class Point(BaseModel):
    x: float = Field(ge=-1e8, le=1e8)
    y: float = Field(ge=-1e8, le=1e8)
    dragging: bool = False


async def broadcast(payload, exclude=None):
    async def send(ws):
        try:
            await asyncio.wait_for(ws.send_json(payload), timeout=0.6)
        except (RuntimeError, TimeoutError, OSError, WebSocketDisconnect):
            connections.pop(ws, None)

    await asyncio.gather(*(send(ws) for ws in list(connections) if ws != exclude))


async def changed():
    def increment():
        with transaction() as (db, _):
            return db.execute(
                "UPDATE spaces SET revision=revision+1 WHERE id='shared' RETURNING revision"
            ).fetchone()["revision"]

    rev = await run_in_threadpool(increment)
    await broadcast({"revision": rev})


@router.websocket("/live")
async def live(ws: WebSocket):
    user = await run_in_threadpool(identify, ws)
    if not acceptable(ws) or not user or user["role"] == "phone":
        await ws.close(code=4403)
        return
    await ws.accept()
    peer = uuid4().hex
    connections[ws] = (user, peer)
    last = 0
    loop = asyncio.get_running_loop()
    checked = loop.time()
    try:
        await ws.send_json({"connected": True})
        while ws in connections:
            try:
                point = await asyncio.wait_for(ws.receive_json(), timeout=15)
            except TimeoutError:
                if not await run_in_threadpool(identify, ws):
                    await ws.close(code=4403)
                    break
                continue
            if loop.time() - checked >= 15:
                checked = loop.time()
                if not await run_in_threadpool(identify, ws):
                    await ws.close(code=4403)
                    break
            if loop.time() - last < 1 / 15:
                continue
            last = loop.time()
            data = Point.model_validate(point)
            await broadcast(
                {"peer": peer, "name": user["name"], **data.model_dump()}, ws
            )
    except (WebSocketDisconnect, ValueError, RuntimeError, ValidationError):
        pass
    finally:
        connections.pop(ws, None)
        await broadcast({"left": peer})
