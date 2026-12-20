"""Budowanie zmian (podgląd „było → będzie”), zapis przez exiftool i dziennik do cofania."""

from __future__ import annotations

import json
import os
import re
import threading

from . import dates, mp4
from .media import FILE_DATE_TAGS, compose_orientation


class OpError(Exception):
    pass


def _fmt_coord(v: float) -> str:
    r = round(v * 1e7) / 1e7
    return str(int(r)) if r == int(r) else repr(r)


def _fmt_num(v: float) -> str:
    return str(int(v)) if v == int(v) else repr(v)


def gps_changes(item: dict, gps: dict | None) -> list:
    cur = item["gpsTags"]
    ch = []

    def put(tag, after):
        before = cur.get(tag)
        if str(before if before is not None else "") != str(after if after is not None else ""):
            ch.append({"tag": tag, "before": before, "after": after})

    if item["kind"] == "video":
        val = None
        if gps:
            alt = str(round(gps["alt"])) if gps.get("alt") is not None else "0"
            val = " ".join([_fmt_coord(gps["lat"]), _fmt_coord(gps["lon"]), alt])
        put("Keys:GPSCoordinates", val)
        put("UserData:GPSCoordinates", val)
        return ch
    put("GPS:GPSLatitude", _fmt_coord(abs(gps["lat"])) if gps else None)
    put("GPS:GPSLatitudeRef", ("S" if gps["lat"] < 0 else "N") if gps else None)
    put("GPS:GPSLongitude", _fmt_coord(abs(gps["lon"])) if gps else None)
    put("GPS:GPSLongitudeRef", ("W" if gps["lon"] < 0 else "E") if gps else None)
    if gps and gps.get("alt") is not None:
        put("GPS:GPSAltitude", _fmt_num(round(abs(gps["alt"]) * 10) / 10))
        put("GPS:GPSAltitudeRef", "1" if gps["alt"] < 0 else "0")
    else:
        put("GPS:GPSAltitude", None)
        put("GPS:GPSAltitudeRef", None)
    return ch


def rotate_changes(item: dict, add_cw: int) -> list:
    if item["kind"] == "video":
        before = item.get("rotation") or 0
        after = (before + add_cw) % 360
        return [] if before == after else [{"tag": "Rotation", "before": str(before), "after": str(after)}]
    before = item.get("orientation")
    after = compose_orientation(before or 1, add_cw)
    if (before or 1) == after:
        return []
    return [{"tag": "IFD0:Orientation", "before": None if before is None else str(before), "after": str(after)}]


def file_date_changes(item: dict, target_naive: int) -> list:
    """Format tylko do odczytu: zamiast metadanych data modyfikacji i utworzenia pliku — Immich bierze ją,
    gdy plik nie ma daty w metadanych."""
    after = dates.exif_date_with_offset(dates.naive_local_to_epoch(target_naive))
    cur = item.get("fileDates") or {}
    return [{"tag": t, "before": cur.get(t), "after": after} for t in FILE_DATE_TAGS
            if (cur.get(t) or "")[:19] != after[:19]]


def only_file_dates(changes: list) -> bool:
    return bool(changes) and all(c["tag"] in FILE_DATE_TAGS for c in changes)


DATE_OPS = {"shift", "set", "filename", "gpsTime"}
RO_NOTE = "format tylko do odczytu — zmieniam datę pliku (Immich jej używa, gdy w pliku nie ma daty)"


_gps_cache: dict[tuple, dict | None] = {}


def gps_time(item: dict, items: list[dict]) -> tuple[int | None, str | None]:
    """Czas z satelitów GPS → (ms UTC, uwaga). Zdjęcia: EXIF; filmy GoPro: ścieżka GPMF (początek nagrania);
    plik bez GPS (np. GPR): zdjęcie o tej samej nazwie i tej samej godzinie na zegarze aparatu."""
    if item.get("gpsUtc") is not None:
        return item["gpsUtc"], None
    if item["kind"] == "video":
        if item["ext"] not in ("mp4", "mov", "m4v"):
            return None, "brak czasu GPS w pliku"
        key = (item["path"], item["size"], item["mtimeMs"])
        if key not in _gps_cache:
            try:
                _gps_cache[key] = mp4.gps_start(item["path"])
            except mp4.Mp4Error as exc:
                return None, f"nie udało się odczytać GPS: {exc}"
            except OSError as exc:
                return None, f"nie udało się odczytać pliku: {exc}"
        g = _gps_cache[key]
        if not g:
            return None, "brak czasu GPS w pliku"
        return g["ts"], None if g["fix"] else "kamera nie miała wtedy pozycji GPS — godzina mniej pewna, sprawdź"
    stem = os.path.splitext(item["path"])[0].lower()
    m = item.get("main")
    for o in items:
        if o is not item and o.get("gpsUtc") is not None and os.path.splitext(o["path"])[0].lower() == stem \
                and m and o.get("main") and abs(o["main"]["local"] - m["local"]) <= 2000:
            return o["gpsUtc"], f"czas GPS z {o['name']}"
    return None, "brak czasu GPS w pliku"


def _f(v, default=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def build(op: dict, items: list[dict]) -> list[dict]:
    """op → [{item, changes, note}]"""
    by_id = {i["id"]: i for i in items}
    sel = [by_id[i] for i in (op.get("ids") or []) if i in by_id]
    res = []
    t = op.get("type")

    def add(item, changes, note=None, target=None):
        if not item["writable"] and t in DATE_OPS:
            m = item.get("main")
            if m and not m["fromFile"]:
                changes, note = [], f"format tylko do odczytu, a data w metadanych ({m['tag']}) ma pierwszeństwo"
            elif target is not None:
                changes, note = file_date_changes(item, target), RO_NOTE
        res.append({"item": item, "changes": changes, "note": note})

    if t == "shift":
        s = round(_f(op.get("seconds")))
        for it in sel:
            from_file = bool(it.get("main") and it["main"]["fromFile"])
            add(it, dates.shift_changes(it, s), "brak daty w metadanych — nic do przesunięcia" if from_file else None,
                it["main"]["local"] + s * 1000 if it.get("main") else None)
    elif t == "set":
        target = dates.parse_input(op.get("target"))
        if target is None:
            raise OpError("Niepoprawna data")
        mode = op.get("mode")
        if mode == "relative":
            # aktywny plik dostaje datę, reszta przesuwa się o tę samą różnicę
            ref = by_id.get(op.get("refId"))
            if not ref or not ref.get("main") or ref["main"]["fromFile"]:
                raise OpError("Plik wzorcowy nie ma daty w metadanych")
            s = round((target - ref["main"]["local"]) / 1000)
            for it in sel:
                add(it, dates.shift_changes(it, s), None, it["main"]["local"] + s * 1000 if it.get("main") else None)
        elif mode == "sequence":
            step = max(0.0, _f(op.get("step")))
            order = op.get("order") or []
            pos = {v: k for k, v in enumerate(order)}
            for i, it in enumerate(sorted(sel, key=lambda x: pos.get(x["id"], -1))):
                tg = target + round(i * step * 1000)
                add(it, dates.set_changes(it, tg), None, tg)
        else:
            for it in sel:
                add(it, dates.set_changes(it, target), None, target)
    elif t == "filename":
        for it in sel:
            cur = it["main"]["local"] if it.get("main") and not it["main"]["fromFile"] else None
            f = dates.from_filename(it["name"], cur)
            if not f:
                add(it, [], "nazwa nie zawiera daty")
                continue
            add(it, dates.set_changes(it, f["naive"]), None if f["withTime"] else "z nazwy tylko data — godzina bez zmian",
                f["naive"])
    elif t == "gpsTime":
        for it in sel:
            ts, note = gps_time(it, items)
            if ts is None:
                add(it, [], note)
                continue
            naive = dates.epoch_to_naive_local(ts // 1000 * 1000)
            add(it, dates.set_changes(it, naive), note, naive)
    elif t == "gps":
        # assignments: [{id, lat, lon, alt}] albo wspólne op.gps dla ids
        lst = op.get("assignments") or [{"id": it["id"], **(op.get("gps") or {})} for it in sel]
        for a in lst:
            it = by_id.get(a.get("id"))
            if not it:
                continue
            alt = a.get("alt")
            add(it, gps_changes(it, {"lat": _f(a.get("lat")), "lon": _f(a.get("lon")),
                                     "alt": None if alt is None or alt == "" else _f(alt)}), a.get("note"))
    elif t == "gpsClear":
        for it in sel:
            add(it, gps_changes(it, None))
    elif t == "rotate":
        lst = op.get("assignments") or [{"id": it["id"], "addCW": op.get("addCW")} for it in sel]
        for a in lst:
            it = by_id.get(a.get("id"))
            if not it:
                continue
            if not it["orientable"]:
                add(it, [], "ten format nie obsługuje obrotu tagiem")
                continue
            add(it, rotate_changes(it, int(_f(a.get("addCW")))))
    else:
        raise OpError(f"Nieznana operacja {t}")
    for r in res:
        if not r["item"]["writable"] and r["changes"] and not only_file_dates(r["changes"]):
            r["note"], r["changes"] = "format tylko do odczytu (exiftool nie zapisze)", []
    return res


# --- zapis -------------------------------------------------------------------------------------

def write_args(changes: list) -> list[str]:
    # "#" = wartość surowa (bez konwersji), pusta = usunięcie tagu
    return [f"-{c['tag']}=" if c.get("after") is None else f"-{c['tag']}#={c['after']}" for c in changes]


def write_file(exif, file: str, changes: list) -> None:
    stdout, stderr = exif.run(["-overwrite_original", "-m", "-api", "QuickTimeUTC=0", *write_args(changes), file])
    if "1 image files updated" not in stdout:
        lines = [ln for ln in (stderr or stdout).strip().splitlines() if not ln.startswith("Warning: [minor]")]
        raise OpError(" ".join(lines) or "brak zmian")


def can_write_fast(item: dict, changes: list) -> bool:
    return mp4.can_edit(item["ext"], changes)


def write_fast(file: str, changes: list) -> None:
    """Same daty w nagłówku filmu, bez przepisywania obrazu i dźwięku."""
    try:
        mp4.edit_dates(file, changes)
    except mp4.Mp4Error as exc:
        raise OpError(f"szybki zapis niemożliwy: {exc} — wybierz przepisanie całego pliku") from exc


def verify(exif, file: str, changes: list) -> str | None:
    """Kontrola po szybkim zapisie: czy exiftool widzi dokładnie te daty."""
    rec = (exif.read_json([file], ["-time:all"]) or [{}])[0]
    for c in changes:
        got, want = rec.get(c["tag"]), c.get("after")
        empty = got is None or dates.is_zero(got)
        if not (empty if want is None or dates.is_zero(want) else got == want):
            return f"kontrola po zapisie: {c['tag']} ma wartość {got} zamiast {want}"
    return None


class Journal:
    """Dziennik operacji (JSON Lines) — ten sam plik i format co wersja 1.x, więc historia zostaje."""

    def __init__(self, file: str):
        self.file = file
        self.lock = threading.Lock()
        self.entries: list[dict] = []
        try:
            with open(file, encoding="utf-8") as f:
                self.entries = [json.loads(ln) for ln in f if ln.strip()]
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        with self.lock:
            os.makedirs(os.path.dirname(self.file), exist_ok=True)
            keep = self.entries[-300:]
            tmp = self.file + ".tmp"
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.write("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in keep))
            os.replace(tmp, self.file)

    def add(self, entry: dict) -> None:
        self.entries.append(entry)
        self.save()

    def list(self) -> list[dict]:
        return [{"id": e["id"], "time": e["time"], "label": e["label"], "folder": e.get("folder"),
                 "count": len(e["files"]), "undone": bool(e.get("undone")), "undoOf": e.get("undoOf")}
                for e in reversed(self.entries)]

    def get(self, id_: str) -> dict | None:
        return next((e for e in self.entries if e["id"] == id_), None)


def leftover_original(tmp: str) -> str:
    return re.sub(r"_exiftool_tmp$", "", tmp, flags=re.I)
