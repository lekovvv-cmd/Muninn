"""Полевые пробы. Не сохранять текст авторов, подписанные ссылки или персональные данные."""

import json
from io import BytesIO

import links
from fastapi import HTTPException
from PIL import Image

URLS = [
    "https://www.tiktok.com/@bude_smachno_razom/video/7676370939742932245",
    "https://www.tiktok.com/@chef_novicki/video/7444868279270788374",
    "https://www.tiktok.com/@tastywow/video/7371461704020004128",
    "https://www.youtube.com/shorts/M7lc1UVf-VE",
]
original = links.request


def probe(url, kind, deadline):
    if kind == "video":
        out["video_probe"] = "offered"
        result = original(url, kind, deadline, probe=True)
        out["video_probe"] = "accessible"
        return result
    return original(url, kind, deadline)


links.request = probe
for url in URLS:
    info = {}
    out = {"url": url}
    try:
        text = links.fetch_text(url, info)
        out["chars"] = len(text)
        out["measurements"] = sum(
            word in text.lower() for word in ["ст. л", "ч. л", "кг", "грам", "ложк"]
        )
    except HTTPException as e:
        out["error"] = str(e.detail)
    out.update(
        {
            k: v
            for k, v in info.items()
            if k
            in [
                "via",
                "platform",
                "description",
                "article",
                "subtitles",
                "media_offered",
                "issue",
            ]
        }
    )
    out["poster"] = False
    if info.get("_poster"):
        try:
            Image.open(BytesIO(info["_poster"])).verify()
            out["poster"] = True
        except OSError:
            pass
    out["bytes"] = len(info.get("_video", b""))
    print(json.dumps(out, ensure_ascii=False), flush=True)
