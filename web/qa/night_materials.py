from PIL import Image, ImageDraw
from tests.test_night import clip

picture = Image.new("RGB", (800, 475), "#eff6db")
draw = ImageDraw.Draw(picture)
draw.text((50, 48), "Garden salad", font_size=44, fill="#18382f")
draw.multiline_text(
    (50, 135),
    "Corn 175 g\nCucumber 80 g\nNo mayonnaise\nChop and mix. Serve cold.",
    font_size=31,
    spacing=15,
    fill="#173b39",
)
picture.save("/tmp/night.png")
open("/tmp/night.mp4", "wb").write(clip(32, "/tmp/night.wav"))
