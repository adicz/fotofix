"""Sztuczny folder ze „zdjęciami” do testów i zrzutów ekranu: rysowane krajobrazy i metadane z typowymi
problemami — aparat z przestawionym zegarem (względem telefonu i względem GPS), zdjęcie z komunikatora
z inną datą w nazwie, plik bez daty, przekręcone zdjęcie, reset zegara, zgrana kaseta z rokiem zgrania
zamiast nagrania. Bez prywatnych zdjęć. Wymaga exiftool i ffmpeg w PATH.

    python tools/demo_photos.py demo
"""

from __future__ import annotations

import math
import random
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

W, H = 1600, 1067
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def scene(seed: int) -> Image.Image:
    """Krajobraz: niebo, słońce, pasma gór, jezioro albo łąka, kilka drzew."""
    r = random.Random(seed)
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    evening = r.random() < 0.25
    top = (60, 90, 170) if not evening else (70, 40, 110)
    bottom = (170, 210, 245) if not evening else (250, 150, 90)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)))
    sx, sy = r.randint(150, W - 150), r.randint(90, 330)
    d.ellipse([sx - 55, sy - 55, sx + 55, sy + 55], fill=(255, 214, 120) if evening else (255, 246, 200))
    for layer in range(3):  # góry od najdalszych
        base = 430 + layer * 120 + r.randint(-30, 30)
        pts, x = [(0, H)], 0
        while x < W + 200:
            pts.append((x, base - r.randint(60, 260 - layer * 60)))
            x += r.randint(120, 260)
        pts.append((W, H))
        shade = 150 - layer * 40
        d.polygon(pts, fill=(shade - 40, shade - 10 + layer * 10, shade + 20 - layer * 30))
        if layer == 0:  # śnieg na szczytach
            for px, py in pts[1:-1]:
                d.polygon([(px - 28, py + 34), (px, py), (px + 28, py + 34)], fill=(240, 244, 250))
    if r.random() < 0.5:  # jezioro
        d.rectangle([0, 860, W, H], fill=(50, 110, 160))
        for _ in range(40):
            y = r.randint(870, H - 5)
            x = r.randint(0, W - 100)
            d.line([(x, y), (x + r.randint(30, 120), y)], fill=(120, 170, 210), width=2)
    else:  # łąka
        d.rectangle([0, 880, W, H], fill=(70, 140, 60))
    for _ in range(r.randint(3, 9)):  # świerki
        tx, ty, s = r.randint(0, W), r.randint(820, 1000), r.randint(40, 90)
        d.polygon([(tx, ty - 3 * s), (tx - s, ty), (tx + s, ty)], fill=(25, 70, 40))
        d.rectangle([tx - 8, ty, tx + 8, ty + 25], fill=(80, 50, 30))
    return img.filter(ImageFilter.GaussianBlur(1.2))


def save(img: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "JPEG", quality=85)


def exif(path: Path, *args: str) -> None:
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-charset", "filename=utf8", *args, str(path)],
                   check=True, creationflags=NO_WINDOW)


def ts(dt: datetime) -> str:
    return dt.strftime("%Y:%m:%d %H:%M:%S")


def main(out: str) -> int:
    root = Path(out)
    if root.exists():
        shutil.rmtree(root)
    r = random.Random(1997)
    trip = root / "Tatry 2024"

    # telefon: czas z sieci, strefa i GPS — wzorzec dla aparatu
    phone, t = [], datetime(2024, 8, 10, 8, 40)
    for i in range(16):
        t += timedelta(minutes=r.randint(6, 55))
        if t.hour >= 19:
            t = t.replace(hour=8, minute=r.randint(10, 50)) + timedelta(days=1)
        lat, lon = 49.20 + 0.03 * math.sin(i / 3), 20.07 + 0.002 * i
        p = trip / f"IMG_{4100 + i}.JPG"
        save(scene(i), p)
        utc = t - timedelta(hours=2)
        exif(p, "-Make=Apple", "-Model=iPhone 15", f"-DateTimeOriginal={ts(t)}", f"-CreateDate={ts(t)}",
             "-OffsetTimeOriginal=+02:00", f"-GPSLatitude={lat}", "-GPSLatitudeRef=N", f"-GPSLongitude={lon}",
             "-GPSLongitudeRef=E", f"-GPSDateStamp={utc:%Y:%m:%d}", f"-GPSTimeStamp={utc:%H:%M:%S}")
        phone.append(t)

    # lustrzanka spóźniona o 1 h 17 min — zdjęcia tych samych scen chwilę po telefonie
    for i, pt in enumerate(sorted(r.sample(phone, 9))):
        p = trip / f"_MG_{2301 + i}.JPG"
        save(scene(100 + i), p)
        exif(p, "-Make=Canon", "-Model=Canon EOS 600D", f"-DateTimeOriginal={ts(pt + timedelta(minutes=2) - timedelta(minutes=77))}")

    # Nikon z modułem GPS: czas z satelitów prawdziwy, zegar aparatu +25 min
    t = datetime(2024, 8, 12, 13, 5)
    for i in range(5):
        t += timedelta(minutes=r.randint(4, 20))
        p = trip / f"DSC_{7010 + i}.JPG"
        save(scene(200 + i), p)
        utc = t - timedelta(hours=2)
        exif(p, "-Make=NIKON CORPORATION", "-Model=NIKON D7000", f"-DateTimeOriginal={ts(t + timedelta(minutes=25))}",
             "-GPSLatitude=49.2317", "-GPSLatitudeRef=N", "-GPSLongitude=19.9817", "-GPSLongitudeRef=E",
             f"-GPSDateStamp={utc:%Y:%m:%d}", f"-GPSTimeStamp={utc:%H:%M:%S}")

    # komunikator: data w nazwie, a w metadanych data przesłania dalej
    p = trip / "IMG-20240811-WA0007.jpg"
    save(scene(300), p)
    exif(p, "-DateTimeOriginal=2024:09:02 21:14:00")

    # skan bez żadnej daty
    save(scene(301).convert("L").convert("RGB"), trip / "skan_001.jpg")

    # przekręcone zdjęcie (piksele obrócone, bez znacznika) — do wykrywania obrotu
    p = trip / f"IMG_{4200}.JPG"
    save(scene(302).rotate(90, expand=True), p)
    exif(p, "-Make=Apple", "-Model=iPhone 15", "-DateTimeOriginal=2024:08:11 12:31:00", "-OffsetTimeOriginal=+02:00")

    # stary aparat po wymianie baterii: reset zegara
    for i in range(3):
        p = root / "Stary aparat" / f"DSCN{i + 1:04d}.JPG"
        save(scene(400 + i), p)
        exif(p, "-Make=NIKON", "-Model=COOLPIX L3", f"-DateTimeOriginal=2000:01:01 00:0{i}:12")

    # zgrana kaseta: pliki z datą zgrania (2015) w folderze '97
    vhs = root / "'97 Kaseta VHS"
    vhs.mkdir(parents=True, exist_ok=True)
    for i, src in enumerate(("testsrc2", "smptebars", "rgbtestsrc")):
        p = vhs / f"{i + 1:02d}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"{src}=size=640x480:rate=25:duration=4",
                        "-f", "lavfi", "-i", "sine=frequency=440:duration=4", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-shortest", "-y", str(p)], check=True, creationflags=NO_WINDOW)
        exif(p, "-api", "QuickTimeUTC=0", f"-QuickTime:CreateDate=2015:03:0{i + 1} 18:2{i}:00",
             f"-Track1:MediaCreateDate=2015:03:0{i + 1} 18:2{i}:00")

    n = sum(1 for f in root.rglob("*") if f.is_file())
    print(f"Gotowe: {n} plików w {root.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "demo"))
