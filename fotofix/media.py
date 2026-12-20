"""Skan folderu i odczyt metadanych do modelu pozycji (ten sam kształt JSON widzi interfejs)."""

from __future__ import annotations

import os
import re

from . import dates

IMAGE_EXT = {"jpg", "jpeg", "png", "tif", "tiff", "webp", "heic", "heif", "avif", "gif", "bmp",
             "dng", "gpr", "cr2", "cr3", "nef", "arw", "orf", "rw2", "raf"}
VIDEO_EXT = {"mp4", "mov", "m4v", "3gp", "3g2", "avi", "mkv", "mts", "m2ts", "wmv", "mpg", "mpeg"}
# Formaty, do których exiftool potrafi zapisać metadane
WRITABLE_EXT = {"jpg", "jpeg", "png", "tif", "tiff", "webp", "heic", "heif", "avif",
                "dng", "gpr", "cr2", "cr3", "nef", "arw", "orf", "rw2", "raf", "mp4", "mov", "m4v", "3gp", "3g2"}
# Obrót przez tag Orientation (HEIC trzyma obrót w kontenerze — pomijamy)
ORIENT_EXT = {"jpg", "jpeg", "png", "tif", "tiff", "webp", "dng", "gpr", "cr2", "nef", "arw", "orf", "rw2", "raf"}
# daty systemu plików — jedyne, które da się ustawić w formatach tylko do odczytu
FILE_DATE_TAGS = ("System:FileModifyDate", "System:FileCreateDate")
SKIP_DIRS = re.compile(r"^(\.|@eaDir$|#recycle$|\$RECYCLE\.BIN$|System Volume Information$)", re.I)

READ_TAGS = ["-time:all", "-gps:all", "-GPSCoordinates", "-Composite:GPSLatitude", "-Composite:GPSLongitude",
             "-Composite:GPSAltitude", "-Orientation", "-Composite:Rotation", "-Composite:ImageSize", "-Model", "-Make",
             "-Duration", "-FileSize"]


def ext_of(path: str) -> str:
    return os.path.splitext(path)[1][1:].lower()


def list_files(root: str, recursive: bool) -> list[str]:
    out: list[str] = []

    def walk(d: str) -> None:
        try:
            entries = sorted(os.scandir(d), key=lambda e: e.name)
        except OSError:
            return
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False):
                    if recursive and not SKIP_DIRS.match(e.name):
                        walk(e.path)
                elif e.is_file():
                    x = ext_of(e.name)
                    if x in IMAGE_EXT or x in VIDEO_EXT:
                        out.append(e.path)
            except OSError:
                continue

    walk(root)
    return out


# EXIF Orientation ↔ (lustro, obrót w prawo)
ORIENT = {1: (0, 0), 2: (1, 0), 3: (0, 180), 4: (1, 180), 5: (1, 270), 6: (0, 90), 7: (1, 90), 8: (0, 270)}


def compose_orientation(o: int | None, add_cw: int) -> int:
    f, r = ORIENT.get(o or 1, ORIENT[1])
    nr = (r + add_cw) % 360
    return next(k for k, v in ORIENT.items() if v == (f, nr))


def model_name(make, model) -> str | None:
    """„Canon” + „Canon EOS 600D” → „Canon EOS 600D”"""
    make = str(make).strip() if make else ""
    model = str(model).strip() if model else ""
    if not model:
        return make or None
    brand = make.split()[0] if make.split() else ""
    return f"{make} {model}" if brand and not model.lower().startswith(brand.lower()) else model


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def rel_path(path: str, root: str) -> str:
    r = os.path.relpath(path, root)
    return "" if r == "." else r


def build_item(file: str, rec: dict | None, root: str, id_: int) -> dict:
    rec = rec or {}
    x = ext_of(file)
    kind = "video" if x in VIDEO_EXT else "image"
    try:
        st = os.stat(file)
    except OSError:
        st = None
    date_tags = dates.extract_date_tags(rec)
    main = dates.main_date(date_tags, rec)
    lat, lon = _num(rec.get("Composite:GPSLatitude")), _num(rec.get("Composite:GPSLongitude"))
    gps = None
    if lat is not None and lon is not None and not (lat == 0 and lon == 0):
        gps = {"lat": lat, "lon": lon, "alt": _num(rec.get("Composite:GPSAltitude"))}
    gps_tags = {k: str(v) for k, v in rec.items() if re.match(r"^(GPS|Keys|UserData|ItemList):GPS", k)}
    size = [int(s) if s.isdigit() else 0 for s in re.split(r"[ x]", str(rec.get("Composite:ImageSize") or ""))]
    # czas z satelitów GPS (UTC) — wzorzec do wykrywania źle ustawionego zegara
    gps_utc = None
    if rec.get("Composite:GPSDateTime"):
        p = dates.parse(re.sub(r"\.\d+", "", str(rec["Composite:GPSDateTime"]), count=1))
        if p and re.match(r"^Z?$", p[1].strip()):
            gps_utc = p[0]
    duration = _num(rec.get("Composite:Duration"))
    if duration is None:
        duration = _num(rec.get("QuickTime:Duration"))
    if main:
        main = {**main, "display": dates.fmt_naive(main["local"])}
    return {
        "id": id_,
        "path": file,
        "rel": rel_path(file, root),
        "name": os.path.basename(file),
        "dir": rel_path(os.path.dirname(file), root),
        "ext": x,
        "kind": kind,
        "size": st.st_size if st else 0,
        "mtimeMs": round(st.st_mtime * 1000) if st else 0,
        "writable": x in WRITABLE_EXT,
        "orientable": (x in WRITABLE_EXT) if kind == "video" else (x in ORIENT_EXT),
        "dates": date_tags,
        "offsets": dates.extract_offset_tags(rec),
        "fileDates": {k: str(rec[k]) for k in FILE_DATE_TAGS if rec.get(k)},
        "main": main,
        "gps": gps,
        "gpsTags": gps_tags,
        "gpsUtc": gps_utc,
        "orientation": _num(rec.get("IFD0:Orientation")),
        "rotation": _num(rec.get("Composite:Rotation")),
        "width": size[0] if size and size[0] else None,
        "height": size[1] if len(size) > 1 and size[1] else None,
        "model": model_name(rec.get("IFD0:Make"),
                            rec.get("IFD0:Model") or rec.get("UserData:Model") or rec.get("Keys:Model")),
        "duration": duration,
    }


def read_items(exif, files: list[str], root: str, start_id: int, on_progress=None, cancelled=None) -> list[dict]:
    items = []
    chunk_size = 150
    for i in range(0, len(files), chunk_size):
        if cancelled and cancelled():
            break
        chunk = files[i:i + chunk_size]
        recs = exif.read_json(chunk, READ_TAGS)
        by_file = {os.path.normcase(os.path.normpath(r.get("SourceFile", ""))): r for r in recs}
        for j, f in enumerate(chunk):
            items.append(build_item(f, by_file.get(os.path.normcase(os.path.normpath(f))), root, start_id + i + j))
        if on_progress:
            on_progress(min(i + chunk_size, len(files)))
    return items
