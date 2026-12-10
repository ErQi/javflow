"""生成应用图标（一次性脚本，产物 assets/icon.ico 已入库）。"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SIZE = 256
image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
draw = ImageDraw.Draw(image)
draw.rounded_rectangle((8, 8, SIZE - 8, SIZE - 8), radius=48, fill=(22, 33, 62, 255))
draw.rounded_rectangle((8, 8, SIZE - 8, SIZE - 8), radius=48, outline=(64, 196, 255, 255), width=6)
font = ImageFont.truetype(r"C:\Windows\Fonts\arialbd.ttf", 108)
text = "JF"
box = draw.textbbox((0, 0), text, font=font)
draw.text(
    ((SIZE - (box[2] - box[0])) / 2 - box[0], (SIZE - (box[3] - box[1])) / 2 - box[1] - 6),
    text,
    font=font,
    fill=(255, 255, 255, 255),
)
draw.rectangle((64, 196, SIZE - 64, 210), fill=(64, 196, 255, 255))

out = Path(__file__).resolve().parents[1] / "assets" / "icon.ico"
out.parent.mkdir(parents=True, exist_ok=True)
image.save(out, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print(out, out.stat().st_size)
