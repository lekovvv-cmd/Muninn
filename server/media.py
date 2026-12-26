"""Входящие источники. Никаких браузерных cookies, скриптов или автоматических переходов."""

from io import BytesIO

import av
from fastapi import HTTPException
from links import Text, address, fetch_text
from PIL import ImageChops, ImageFilter, ImageStat
from storage import check

__all__ = ["Text", "address", "cover_quality", "fetch_text", "frames", "video_type"]


def cover_quality(im):
    thumb = im.convert("L")
    thumb.thumbnail((240, 240))
    stats = ImageStat.Stat(thumb)
    mean = stats.mean[0]
    if mean < 24 or mean > 249 or stats.stddev[0] < 7:
        return -1.0
    edge = thumb.filter(ImageFilter.FIND_EDGES)
    if min(edge.size) > 6:
        edge = edge.crop((2, 2, edge.width - 2, edge.height - 2))
    focus = ImageStat.Stat(edge).stddev[0]
    if focus < 7:
        return -1.0
    return focus * min(1.0, mean / 80, (255 - mean) / 65)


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
