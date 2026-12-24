"""Входящие источники. Никаких браузерных cookies, скриптов или автоматических переходов."""

import http.client
import ipaddress
import json
import re
import socket
import time
from html.parser import HTMLParser
from io import BytesIO
from urllib.parse import quote, urljoin, urlsplit

import av
from fastapi import HTTPException
from PIL import ImageChops, ImageStat
from storage import check


class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = None
        self.content = []
        self.caption = []
        self.tracks = []
        self.title = []

    def handle_starttag(self, tag, attrs):
        if self.hidden:
            return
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
        if tag == "track":
            a = dict(attrs)
            if a.get("kind") in ("subtitles", "captions") and a.get("src"):
                self.tracks.append(a["src"])
        if tag == "meta":
            a = dict(attrs)
            if (a.get("property") or a.get("name")) in (
                "og:description",
                "description",
                "twitter:description",
            ) and a.get("content"):
                self.caption.append(a["content"])

    def handle_endtag(self, tag):
        if tag == self.hidden:
            self.hidden = None

    def handle_data(self, data):
        if self.hidden == "title":
            self.title.append(data.strip())
        if not self.hidden and data.strip():
            self.content.append(data.strip())

    def result(self):
        clean = "\n".join(
            dict.fromkeys(x.strip() for x in self.caption + self.content)
        ).replace("\x00", "")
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
            ip.version == 4
            and ip.is_global
            and not ip.is_multicast
            or ip.version == 6
            and ip.is_global
            and not ip.is_multicast
            and not ip.ipv4_mapped
            and not ip.sixtofour
            and not ip.teredo
            and ip not in ipaddress.ip_network("64:ff9b::/96"),
            "Локальные и служебные адреса недоступны",
        )
    return addresses[0][4][0]


def fetch_text(url, info=None, track=False, oembed=False):
    deadline = time.monotonic() + 14
    try:
        for _ in range(4):
            parts = urlsplit(url)
            check(
                parts.scheme == "https"
                and parts.hostname
                and not parts.username
                and not parts.password
                and parts.port in (None, 443)
                and "%" not in parts.hostname
                and len(url) < 4096,
                "Для импорта нужна открытая страница HTTPS",
            )
            host = parts.hostname.encode("idna").decode("ascii")
            if info is not None and not oembed and parts.scheme == "https":
                # Only a recognised public permalink is passed to the platform's own endpoint.
                if host in ("www.tiktok.com", "tiktok.com") and re.fullmatch(
                    r"/@[A-Za-z0-9._]+/video/[0-9]+/?", parts.path
                ):
                    try:
                        title = fetch_text(
                            "https://www.tiktok.com/oembed?url=https://www.tiktok.com"
                            + parts.path,
                            oembed=True,
                        )
                        if title:
                            info.update(
                                site=host,
                                title=title[:200],
                                description=True,
                                via="oEmbed",
                            )
                            return title
                    except HTTPException:
                        pass
                if host in ("youtube.com", "www.youtube.com", "youtu.be"):
                    from urllib.parse import parse_qs

                    video = (
                        parts.path.strip("/")
                        if host == "youtu.be"
                        else parse_qs(parts.query).get("v", [""])[0]
                    )
                    if re.fullmatch(r"[a-zA-Z0-9_-]{11}", video):
                        try:
                            title = fetch_text(
                                "https://www.youtube.com/oembed?format=json&url=https://www.youtube.com/watch?v="
                                + video,
                                oembed=True,
                            )
                            if title:
                                info.update(
                                    site=host,
                                    title=title[:200],
                                    description=False,
                                    via="oEmbed",
                                )
                                return title
                        except HTTPException:
                            pass
            ip = address(host)
            # TLS проверяет исходное имя, TCP работает с уже проверенным адресом.
            conn = http.client.HTTPSConnection(host, timeout=4)
            conn._create_connection = lambda addr, timeout, source, ip=ip: (
                socket.create_connection((ip, 443), timeout)
            )
            try:
                path = quote(parts.path or "/", safe="/%:@,;=+~")
                if parts.query:
                    path += "?" + quote(parts.query, safe="?%&=:/,+;@")
                conn.request(
                    "GET",
                    path,
                    headers={
                        "User-Agent": "Muninn/2",
                        "Accept": "application/json"
                        if oembed
                        else "text/html,text/plain,text/vtt",
                    },
                )
                res = conn.getresponse()
                if res.status in (301, 302, 303, 307, 308):
                    url = urljoin(url, res.getheader("Location", ""))
                    continue
                check(res.status == 200, "Страница недоступна или требует входа")
                kind = res.headers.get_content_type()
                check(
                    (
                        kind in ("text/html", "text/plain")
                        or (oembed and kind == "application/json")
                        or (track and kind == "text/vtt")
                    )
                    and res.getheader("Content-Encoding", "identity") == "identity",
                    "Страница не содержит открытого текста",
                )
                buf = bytearray()
                while chunk := res.read1(65536):
                    check(
                        len(buf) + len(chunk) <= 2_000_000
                        and time.monotonic() < deadline,
                        "Страница слишком большая или загружается слишком долго",
                    )
                    buf.extend(chunk)
                charset = res.headers.get_content_charset() or "utf-8"
                check(
                    charset in ("utf-8", "windows-1251", "iso-8859-1", "us-ascii"),
                    "Неизвестная кодировка",
                )
                raw = buf.decode(charset, errors="replace")
                if oembed:
                    payload = json.loads(raw)
                    check(
                        isinstance(payload, dict)
                        and isinstance(payload.get("title"), str),
                        "Нет открытых метаданных",
                    )
                    return payload["title"].strip().replace(chr(0), "")[:2000]
                parser = Text()
                if kind == "text/plain":
                    parser.handle_data(raw)
                else:
                    parser.feed(raw)
                if track:
                    return raw[:16000].replace(chr(0), "")
                if info is not None:
                    info["site"] = host
                    info["title"] = " ".join(parser.title)[:200]
                    info["description"] = bool(parser.caption)
                    if parser.tracks:
                        try:
                            subs = fetch_text(
                                urljoin(url, parser.tracks[0]), track=True
                            )
                            if subs.strip():
                                info["subtitles"] = True
                                parser.caption.insert(0, subs)
                        except HTTPException:
                            info["subtitles"] = False
                    if any(
                        host == domain or host.endswith("." + domain)
                        for domain in (
                            "youtube.com",
                            "youtu.be",
                            "tiktok.com",
                            "instagram.com",
                        )
                    ):
                        parser.content.clear()
                    info["article"] = bool(parser.content)
                return parser.result()
            finally:
                conn.close()
    except HTTPException:
        raise
    except (ValueError, OSError, http.client.HTTPException, UnicodeError, IndexError):
        check(
            False, "Не удалось получить страницу. Попробуйте позже или добавьте текст."
        )
    check(False, "Слишком много перенаправлений")


def video_type(data):
    if data[4:8] == b"ftyp":
        return "video/mp4"
    if data[:4] == bytes.fromhex("1a45dfa3"):
        return "video/webm"


def scenes(clip, stream, duration):
    # Decode once for clips. Bound candidate count and retained images.
    picks = []
    last = None
    next_sample = 0
    gap = max(0.125, duration / 180)
    for n, frame in enumerate(clip.decode(stream)):
        if n > 11000:
            break
        seconds = float(frame.time or 0)
        if seconds < next_sample:
            continue
        next_sample = seconds + gap - 0.01
        thumb = frame.reformat(width=80, height=48, format="rgb24").to_image()

        def delta(a, b):
            return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3

        change = delta(last, thumb) if last else 256
        last = thumb
        if change < 1.6 or any(delta(thumb, t) < 1.6 for _, _, t, _ in picks):
            continue
        if len(picks) >= 5 and change <= picks[-1][0]:
            continue
        photo = frame.to_image()
        photo.thumbnail((1280, 1280))
        out = BytesIO()
        photo.save(out, format="JPEG", quality=90)
        picks.append((change, round(seconds, 2), thumb, out.getvalue()))
        picks.sort(key=lambda x: -x[0])
        del picks[5:]
    check(picks, "Нет читаемых кадров")
    return sorted((t, raw) for _, t, _, raw in picks)


def frames(data, mime, adaptive=False, probe=False):
    try:
        with av.open(
            BytesIO(data),
            format="mov" if mime == "video/mp4" else "webm",
            options={
                "protocol_whitelist": "pipe",
                "enable_drefs": "0",
                "use_absolute_path": "0",
            },
        ) as clip:
            stream = clip.streams.video[0]
            check(
                0 < stream.cctx.width * stream.cctx.height <= 4096 * 2160,
                "Разрешение видео больше 4K",
            )
            duration = (clip.duration or 0) / av.time_base
            check(
                0 < duration <= 180, "Нужен ролик с известной длительностью до 3 минут"
            )
            if probe:
                return []
            stream.cctx.thread_count = 1
            if adaptive:
                return scenes(clip, stream, duration)
            samples = []
            for fraction in (0, 0.23, 0.47, 0.71, 0.92):
                target = duration * fraction
                clip.seek(int(target / stream.time_base), stream=stream, backward=True)
                for n, frame in enumerate(clip.decode(stream)):
                    if n >= 180:
                        break
                    seconds = float(frame.time or 0)
                    if seconds + 0.05 < target:
                        continue
                    if samples and seconds <= samples[-1][0]:
                        break
                    photo = frame.to_image()
                    photo.thumbnail((1280, 1280))
                    out = BytesIO()
                    photo.save(out, format="JPEG", quality=90)
                    samples.append((round(seconds, 2), out.getvalue()))
                    break
            check(samples, "Не удалось получить кадры ролика")
            return samples
    except HTTPException:
        raise
    except (
        ValueError,
        TypeError,
        IndexError,
        OverflowError,
        OSError,
        ZeroDivisionError,
        av.FFmpegError,
    ):
        check(False, "Не удалось прочитать видео. Используйте MP4 или WebM.")
