"""Проверка открытых источников без очереди и передачи в облачную модель."""
import json
import media
from fastapi import HTTPException

for url in ["https://example.org/","https://www.tiktok.com/@scout2015/video/6718335390845095173","https://www.youtube.com/watch?v=M7lc1UVf-VE"]:
    record={"url":url}
    try:
        info={}
        value=media.fetch_text(url,info)
        record.update(characters=len(value),description=info.get("description"),via=info.get("via","html"),subtitles=bool(info.get("subtitles")))
    except HTTPException as e:
        record.update(error=e.detail)
    print(json.dumps(record,ensure_ascii=False))