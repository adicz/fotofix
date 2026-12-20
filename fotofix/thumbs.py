"""Miniatury i podglądy — tylko w pamięci podręcznej aplikacji (%LOCALAPPDATA%\\FotoFix\\cache),
nigdy w folderze ze zdjęciami."""

from __future__ import annotations

import hashlib
import io
import os
import secrets
import subprocess
import threading
import time
from collections import OrderedDict

from PIL import Image, ImageOps

from .exiftool import NO_WINDOW

Image.MAX_IMAGE_PIXELS = 500_000_000  # panoramy; ochrona przed „bombami” zostaje dla większych
FFMPEG = os.environ.get("FFMPEG_PATH") or "ffmpeg"
PIL_EXT = {"jpg", "jpeg", "png", "tif", "tiff", "webp", "avif", "gif", "bmp"}
# obrót podglądów osadzonych (RAW/HEIC) wg Orientation
ORIENT_ANGLE = {3: 180, 6: 90, 8: 270}


def _jpeg(img: Image.Image, size: int) -> bytes:
    img.thumbnail((size, size), Image.Resampling.LANCZOS)
    if img.mode not in ("RGB", "L"):
        bg = Image.new("RGB", img.size, (255, 255, 255))
        rgba = img.convert("RGBA")
        bg.paste(rgba, mask=rgba.getchannel("A"))
        img = bg
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=82)
    return buf.getvalue()


def _run_buffer(args: list[str]) -> bytes:
    p = subprocess.run(args, capture_output=True, creationflags=NO_WINDOW, timeout=120)
    if p.returncode == 0 and p.stdout:
        return p.stdout
    msg = p.stderr.decode("utf-8", "replace").strip().splitlines()
    raise RuntimeError(msg[-1] if msg else f"{args[0]} kod {p.returncode}")


class Thumbs:
    def __init__(self, cache_dir: str, exif):
        self.dir = cache_dir
        self.exif = exif
        self.limit = threading.BoundedSemaphore(4)
        self.mem: OrderedDict[str, bytes] = OrderedDict()  # mały LRU dużych podglądów
        self.mem_lock = threading.Lock()
        self.max_age_days, self.max_bytes = 30, 1024 ** 3
        os.makedirs(self.dir, exist_ok=True)

    @staticmethod
    def key(item: dict, size: int) -> str:
        return hashlib.sha1(f"{item['path']}|{item['mtimeMs']}|{item['size']}|{size}".encode()).hexdigest()

    # obraz w orientacji wyświetlania, przeskalowany do `size` (dłuższy bok)
    def render(self, item: dict, size: int) -> bytes:
        if item["kind"] == "video":
            return self.video_frame(item, size)
        if item["ext"] in PIL_EXT:
            with Image.open(item["path"]) as img:
                img.draft("RGB", (size, size))  # JPEG: dekodowanie od razu w mniejszej skali
                img = ImageOps.exif_transpose(img)
                return _jpeg(img, size)
        # HEIC i RAW: najpierw ffmpeg (HEIC), potem podgląd osadzony przez exiftool
        if item["ext"] in ("heic", "heif"):
            try:
                return self.ffmpeg_image(item["path"], size)
            except Exception:
                pass
        for tag in ("JpgFromRaw", "PreviewImage", "OtherImage", "ThumbnailImage"):
            tmp = os.path.join(self.dir, f"tmp-{os.getpid()}-{secrets.token_hex(4)}.jpg")
            try:
                self.exif.run(["-b", f"-{tag}", "-W", tmp, item["path"]])
                if os.path.exists(tmp) and os.path.getsize(tmp) > 0:
                    with Image.open(tmp) as img:
                        img.load()
                        angle = ORIENT_ANGLE.get(item.get("orientation") or 1, 0)
                        if angle:
                            img = img.rotate(-angle, expand=True)
                        return _jpeg(img, size)
            except Exception:
                pass
            finally:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
        # RAW bez podglądu w środku (np. GPR z GoPro): obraz z JPG o tej samej nazwie obok
        jpg = os.path.splitext(item["path"])[0] + ".jpg"
        if item["ext"] != "jpg" and os.path.exists(jpg):
            with Image.open(jpg) as img:
                img.draft("RGB", (size, size))
                return _jpeg(ImageOps.exif_transpose(img), size)
        return self.ffmpeg_image(item["path"], size)

    @staticmethod
    def ffmpeg_image(file: str, size: int, pre: list[str] | None = None) -> bytes:
        return _run_buffer([FFMPEG, "-v", "error", *(pre or []), "-i", file, "-frames:v", "1",
                            "-vf", f"scale={size}:{size}:force_original_aspect_ratio=decrease", "-q:v", "4",
                            "-f", "image2pipe", "-c:v", "mjpeg", "-"])

    def video_frame(self, item: dict, size: int) -> bytes:
        at = 1 if item.get("duration") and item["duration"] > 2 else 0
        try:
            return self.ffmpeg_image(item["path"], size, ["-ss", str(at)])
        except Exception:
            return self.ffmpeg_image(item["path"], size)

    def _render_limited(self, item: dict, size: int) -> bytes:
        with self.limit:
            return self.render(item, size)

    def thumb(self, item: dict, size: int = 320) -> bytes:
        file = os.path.join(self.dir, self.key(item, size) + ".jpg")
        try:
            st = os.stat(file)
            # znacznik użycia dla sprzątania (raz na dobę wystarczy)
            if time.time() - st.st_mtime > 86400:
                os.utime(file)
            with open(file, "rb") as f:
                return f.read()
        except OSError:
            pass
        buf = self._render_limited(item, size)
        tmp = f"{file}.{secrets.token_hex(3)}.part"
        with open(tmp, "wb") as f:
            f.write(buf)
        os.replace(tmp, file)
        return buf

    def preview(self, item: dict, size: int = 1800) -> bytes:
        k = self.key(item, size)
        with self.mem_lock:
            if k in self.mem:
                self.mem.move_to_end(k)
                return self.mem[k]
        buf = self._render_limited(item, size)
        with self.mem_lock:
            self.mem[k] = buf
            while len(self.mem) > 12:
                self.mem.popitem(last=False)
        return buf

    def _files(self) -> list[tuple[str, int, float]]:
        out = []
        for name in os.listdir(self.dir):
            if name.endswith(".jpg") and not name.startswith("tmp-"):
                p = os.path.join(self.dir, name)
                try:
                    st = os.stat(p)
                    out.append((p, st.st_size, st.st_mtime))
                except OSError:
                    pass
        return out

    def stats(self) -> dict:
        lst = self._files()
        return {"files": len(lst), "bytes": sum(s for _, s, _ in lst),
                "maxAgeDays": self.max_age_days, "maxBytes": self.max_bytes}

    def prune(self, max_age_days: int = 30, max_bytes: int = 1024 ** 3) -> int:
        """Usuwa miniatury nieużywane od `max_age_days`, potem najstarsze, aż całość zmieści się w `max_bytes`."""
        self.max_age_days, self.max_bytes = max_age_days, max_bytes
        cutoff = time.time() - max_age_days * 86400
        removed = 0
        for p, _, used in self._files():
            if used < cutoff:
                try:
                    os.unlink(p)
                    removed += 1
                except OSError:
                    pass
        lst = sorted(self._files(), key=lambda f: f[2])
        total = sum(s for _, s, _ in lst)
        for p, s, _ in lst:
            if total <= max_bytes:
                break
            try:
                os.unlink(p)
                total -= s
                removed += 1
            except OSError:
                pass
        # pozostałości po wyciąganiu podglądów RAW i przerwanym zapisie
        for name in os.listdir(self.dir):
            if name.startswith("tmp-") or name.endswith(".part"):
                try:
                    os.unlink(os.path.join(self.dir, name))
                except OSError:
                    pass
        return removed

    def clear(self) -> None:
        for name in os.listdir(self.dir):
            try:
                os.unlink(os.path.join(self.dir, name))
            except OSError:
                pass
        with self.mem_lock:
            self.mem.clear()
