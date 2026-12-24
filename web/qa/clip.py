"""Синтетическое видео из отрисованных браузером страниц."""

from pathlib import Path
import av
from PIL import Image

with av.open("/tmp/test.mp4", "w", format="mp4") as clip:
    stream = clip.add_stream("mpeg4", rate=10)
    stream.cctx.width = 720
    stream.cctx.height = 432
    stream.cctx.pix_fmt = "yuv420p"
    voice = Path("/cases/voice.wav")
    if voice.is_file():
        audio = clip.add_stream("aac", rate=44100)
        audio.cctx.layout = "mono"
    for k in range(70):
        image = Image.open("/tmp/frame.png").convert("RGB")
        image.thumbnail((685, 398))
        background = Image.new("RGB", (720, 432), "#fff6df")
        background.paste(image, (20 + k, 40))
        frame = av.VideoFrame.from_image(background)
        for packet in stream.encode(frame):
            clip.mux(packet)
    for packet in stream.encode():
        clip.mux(packet)
    if voice.is_file():
        with av.open(str(voice)) as wav:
            for frame in wav.decode(audio=0):
                for packet in audio.encode(frame):
                    clip.mux(packet)
        for packet in audio.encode():
            clip.mux(packet)
