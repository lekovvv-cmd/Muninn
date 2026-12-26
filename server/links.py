"""Статический импорт публичных HTTPS-источников без браузерного сеанса."""

import http.client
import ipaddress
import json
import re
import socket
import time
from html.parser import HTMLParser
from urllib.parse import parse_qs, quote, urljoin, urlsplit

from fastapi import HTTPException
from storage import VIDEO_LIMIT, check


class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = None
        self.content = []
        self.caption = []
        self.title = []
        self.poster = []
        self.video = []
        self.tracks = []
        self.embedded = []
        self.collect = False

    def handle_starttag(self, tag, attrs):
        if self.hidden:
            return
        a = dict(attrs)
        if tag in {
            "script",
            "style",
            "noscript",
            "svg",
            "template",
            "iframe",
            "nav",
            "footer",
            "title",
        }:
            self.hidden = tag
            self.collect = tag == "script" and a.get("id") in (
                "__UNIVERSAL_DATA_FOR_REHYDRATION__",
                "SIGI_STATE",
            )
        if (
            tag == "track"
            and a.get("kind") in ("subtitles", "captions")
            and a.get("src")
        ):
            self.tracks.append(a["src"])
        if tag == "meta" and a.get("content"):
            key = (a.get("property") or a.get("name") or "").lower()
            for field, props in [
                (
                    self.caption,
                    ("description", "og:description", "twitter:description"),
                ),
                (self.poster, ("og:image", "og:image:secure_url", "twitter:image")),
                (self.title, ("og:title", "twitter:title")),
                (self.video, ("og:video", "og:video:secure_url", "og:video:url")),
            ]:
                if key in props:
                    field.append(a["content"])
        if tag == "video" and a.get("poster"):
            self.poster.append(a["poster"])
        if (
            tag == "video"
            or (tag == "source" and (a.get("type") or "").startswith("video/"))
        ) and a.get("src"):
            self.video.append(a["src"])

    def handle_data(self, data):
        if self.collect:
            self.embedded.append(data)
        elif self.hidden == "title":
            self.title.append(data.strip())
        elif not self.hidden and data.strip():
            self.content.append(data.strip())

    def handle_endtag(self, tag):
        if tag == self.hidden:
            self.hidden = None
            self.collect = False

    def result(self):
        clean = "\n".join(
            dict.fromkeys(x.strip() for x in self.caption + self.content)
        ).replace("\0", "")
        check(
            len(clean) >= 35,
            "На странице нет доступного описания. Добавьте скриншот или текст.",
        )
        return clean[:24000]


def address(host):
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    for entry in addresses:
        ip = ipaddress.ip_address(entry[4][0])
        check(
            ip.is_global
            and not ip.is_multicast
            and not ip.is_reserved
            and (
                ip.version == 4
                or (
                    not ip.ipv4_mapped
                    and not ip.sixtofour
                    and not ip.teredo
                    and ip not in ipaddress.ip_network("64:ff9b::/96")
                )
            ),
            "Локальные и служебные адреса недоступны",
        )
    return addresses[0][4][0]


def parts_of(url):
    p = urlsplit(url)
    check(
        p.scheme == "https"
        and p.hostname
        and p.username is None
        and p.password is None
        and p.port in (None, 443)
        and "%" not in p.hostname
        and "\\" not in p.netloc
        and len(url) < 4096
        and not any(ord(c) < 32 for c in url),
        "Для импорта нужна открытая страница HTTPS",
    )
    return p


def platform(host):
    for platform, domains in (
        ("tiktok", ("tiktok.com",)),
        ("youtube", ("youtube.com", "youtu.be")),
        ("instagram", ("instagram.com",)),
    ):
        if any(host == d or host.endswith("." + d) for d in domains):
            return platform
    return "web"


def canonical(url):
    p = parts_of(url)
    network = platform(p.hostname)
    if network == "youtube":
        m = re.fullmatch(r"/(?:shorts/|embed/|live/)?([a-zA-Z0-9_-]{11})/?", p.path)
        video = m[1] if m else parse_qs(p.query).get("v", [""])[0]
        if re.fullmatch(r"[a-zA-Z0-9_-]{11}", video):
            return "https://www.youtube.com/watch?v=" + video
    if network == "tiktok" and re.fullmatch(r"/@[\w.]+/video/\d{10,22}/?", p.path):
        return "https://www.tiktok.com" + p.path.rstrip("/")
    return p._replace(fragment="").geturl()


FORMATS = {
    "page": ("text/html", "text/plain"),
    "track": ("text/vtt", "text/plain", "application/x-subrip"),
    "json": ("application/json",),
    "poster": ("image/jpeg", "image/png", "image/webp"),
    "video": ("video/mp4", "video/webm", "application/octet-stream"),
}
LIMITS = {
    "page": 2000000,
    "json": 128000,
    "track": 450000,
    "poster": 4000000,
    "video": VIDEO_LIMIT,
}


def request(url, kind, deadline, *, probe=False):
    try:
        # Validate and pin each hop, including media, thumbnails and redirects.
        for _ in range(4):
            p = parts_of(url)
            host = p.hostname.encode("idna").decode("ascii")
            ip = address(host)
            remaining = deadline - time.monotonic()
            check(remaining > 0, "Время импорта истекло")
            conn = http.client.HTTPSConnection(host, timeout=min(5, remaining))
            conn._create_connection = lambda addr, timeout, source, ip=ip: (
                socket.create_connection((ip, 443), timeout)
            )
            try:
                path = quote(p.path or "/", safe="/%:@,;=+~")
                if p.query:
                    path += "?" + quote(p.query, safe="?%&=:/,+;@")
                conn.request(
                    "HEAD" if probe else "GET",
                    path,
                    headers={
                        "User-Agent": "Muninn/4",
                        "Accept": ", ".join(FORMATS[kind]),
                        "Accept-Encoding": "identity",
                    },
                )
                res = conn.getresponse()
                if res.status in (301, 302, 303, 307, 308):
                    loc = res.getheader("Location")
                    check(loc, "Нет адреса перенаправления")
                    url = urljoin(url, loc)
                    continue
                check(res.status == 200, "Ресурс недоступен или требует входа")
                mime = res.headers.get_content_type()
                check(
                    mime in FORMATS[kind]
                    and res.getheader("Content-Encoding", "identity") == "identity",
                    "Неподдерживаемый тип ресурса",
                )
                limit = LIMITS[kind]
                check(
                    0 <= int(res.getheader("Content-Length", "0")) <= limit,
                    "Слишком большой файл",
                )
                if probe:
                    return b"", url, mime
                buf = bytearray()
                while chunk := res.read1(65536):
                    check(
                        len(buf) + len(chunk) <= limit and time.monotonic() < deadline,
                        "Превышено время или размер загрузки",
                    )
                    buf.extend(chunk)
                if kind in ("poster", "video"):
                    return bytes(buf), url, mime
                charset = (res.headers.get_content_charset() or "utf-8").lower()
                check(
                    charset in ("utf-8", "windows-1251", "iso-8859-1", "us-ascii"),
                    "Неизвестная кодировка",
                )
                return (
                    buf.decode(charset, errors="replace").replace("\0", ""),
                    url,
                    mime,
                )
            finally:
                conn.close()
    except HTTPException:
        raise
    except (ValueError, OSError, http.client.HTTPException, IndexError, UnicodeError):
        check(False, "Не удалось получить ресурс. Попробуйте позже или добавьте текст.")
    check(False, "Слишком много перенаправлений")


def clean(x):
    return x.replace("\0", "").strip() if isinstance(x, str) else ""


def obj(x):
    return x if isinstance(x, dict) else {}


def tiktok(page, url, info):
    video_id = urlsplit(url).path.rstrip("/").split("/")[-1]
    for raw in page.embedded:
        try:
            root = obj(json.loads(raw))
        except (ValueError, RecursionError):
            continue
        detail = obj(obj(root.get("__DEFAULT_SCOPE__")).get("webapp.video-detail"))
        post = obj(obj(detail.get("itemInfo")).get("itemStruct")) or obj(
            obj(root.get("ItemModule")).get(video_id)
        )
        if not post or str(post.get("id")) != video_id:
            continue
        if (
            post.get("privateItem")
            or post.get("secret")
            or detail.get("statusCode", 0) not in (0, "0")
        ):
            page.caption.clear()
            page.tracks.clear()
            page.video.clear()
            page.poster.clear()
            info["restricted"] = True
            return
        desc = clean(post.get("desc"))
        if desc:
            page.caption = [desc]
            info["via"] = "TikTok"
        video = obj(post.get("video"))
        for key in ["cover", "originCover"]:
            if a := clean(video.get(key)):
                page.poster.append(a)
        for sub in (
            (video.get("subtitleInfos") or [])
            if isinstance(video.get("subtitleInfos"), list)
            else []
        ):
            if a := clean(obj(sub).get("Url") or obj(sub).get("url")):
                page.tracks.append(a)
        # Only the public download supplied by the page. Never synthesize stream URLs.
        page.video.clear()
        if (
            post.get("downloadSetting") not in (3, "3")
            and post.get("allowDownload") is not False
            and obj(post.get("videoControl")).get("preventDownload") is not True
            and (src := clean(video.get("downloadAddr")))
        ):
            page.video.append(src)
        break


def youtube(page, raw, base):
    # Parse only a public, matching player response. Never evaluate page code.
    match = re.search(r"\bytInitialPlayerResponse\s*=\s*(?=\{)", raw)
    if not match:
        return
    try:
        data = obj(json.JSONDecoder().raw_decode(raw, match.end())[0])
    except (ValueError, RecursionError):
        return
    details = obj(data.get("videoDetails"))
    video_id = parse_qs(urlsplit(base).query).get("v", [""])[0]
    if not video_id or details.get("videoId") != video_id:
        return
    if obj(data.get("playabilityStatus")).get("status") != "OK":
        page.tracks.clear()
        return
    if title := clean(details.get("title")):
        page.title.append(title)
    thumbs = obj(details.get("thumbnail")).get("thumbnails")
    if isinstance(thumbs, list):
        for t in reversed(thumbs):
            if src := clean(obj(t).get("url")):
                page.poster.append(src)
    tracks = obj(obj(data.get("captions")).get("playerCaptionsTracklistRenderer")).get(
        "captionTracks"
    )
    if isinstance(tracks, list):
        for track in tracks:
            if src := clean(obj(track).get("baseUrl")):
                page.tracks.append(src + ("&" if "?" in src else "?") + "fmt=vtt")


def fetch_text(url, info=None):
    import media

    want_media = info is not None
    if info is None:
        info = {}
    try:
        base = canonical(url)
    except ValueError:
        check(False, "Некорректная ссылка")
    page = Text()
    deadline = time.monotonic() + 34
    failure = None
    raw = ""
    try:
        raw, final, mime = request(base, "page", min(deadline, time.monotonic() + 14))
        base = canonical(final)
        if mime == "text/plain":
            page.handle_data(raw)
        else:
            page.feed(raw)
    except HTTPException as e:
        failure = e
    except (ValueError, AssertionError, RecursionError):
        failure = HTTPException(422, "Не удалось прочитать страницу")
    site = urlsplit(base).hostname
    network = platform(site)
    info.update(site=site, platform=network, canonical=base, via="html")
    if network != "web":
        page.content.clear()
    if network == "tiktok":
        page.video.clear()
        tiktok(page, base, info)
    if network == "youtube":
        page.video.clear()
        page.caption.clear()
        youtube(page, raw, base)
    endpoint = {
        "youtube": "https://www.youtube.com/oembed?format=json&url=",
        "tiktok": "https://www.tiktok.com/oembed?url=",
    }.get(network)
    if endpoint and not info.get("restricted"):
        try:
            raw, _, _ = request(endpoint + quote(base, safe=":/@?="), "json", deadline)
            objdata = obj(json.loads(raw))
            if title := clean(objdata.get("title")):
                page.title.insert(0, title)
                if info["via"] == "html":
                    info["via"] = "oEmbed"
            if thumb := clean(objdata.get("thumbnail_url")):
                page.poster.insert(0, thumb)
        except (HTTPException, ValueError, RecursionError):
            pass
    title = next((clean(t)[:200] for t in page.title if clean(t)), "")
    if title:
        info["title"] = title
    caption = next(
        (
            clean(c)
            for c in page.caption
            if len(clean(c)) >= 20
            and (clean(c) != title or info["via"] == "TikTok")
            and not re.search(
                r"watch .* on tiktok|make your day|log in to tiktok|войдите в tiktok",
                c,
                re.IGNORECASE,
            )
        ),
        "",
    )
    article = "\n".join(dict.fromkeys(page.content))[:18000]
    if len(article) < 35 or article == title:
        article = ""
    subs = ""

    def get(src, kind):
        try:
            return request(urljoin(base, src), kind, deadline)[0]
        except (HTTPException, ValueError):
            return None

    for src in page.tracks[:2]:
        track = get(src, "track")
        if track and "-->" in track:
            subs = re.sub(r"<[^>]{0,256}>", "", track[:16000]).strip()
            break
    if want_media:
        for src in page.video[:1]:
            info["media_offered"] = True
            data = get(src, "video")
            if data and media.video_type(data):
                info["_video"] = data
                break
            info["issue"] = "Видеофайл по ссылке недоступен"
        for src in page.poster[:2]:
            if (data := get(src, "poster")) and not media.video_type(data):
                info["_poster"] = data
                break
    info.update(description=bool(caption), article=bool(article), subtitles=bool(subs))
    parts = []
    if caption:
        parts.append("Описание\n" + caption[:10000])
    if subs:
        parts.append("Субтитры\n" + subs)
    if article:
        parts.append(article)
    if not parts and "_video" not in info:
        if failure and not title:
            raise failure
        check(False, "Нет доступного содержания. Прикрепите файл или снимок.")
    return "\n\n".join(parts)[:32000]
