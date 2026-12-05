"""Daty w metadanych: rozpoznanie, data główna (jak w Immichu), przesuwanie, data z nazwy pliku.

Czas trzymany jest w milisekundach jako liczba całkowita:
- „naive” — czas ścienny zapisany tak, jakby był UTC (2024:05:12 14:30:00 → ms od 1970-01-01 00:00),
- „epoch” — prawdziwa chwila (ms od 1970-01-01 UTC).
Ten sam format widzi interfejs (pola `local` i `ts`)."""

from __future__ import annotations

import calendar
import re
import time
from datetime import datetime, timedelta, timezone

DATE_RE = re.compile(r"^(\d{4}):(\d{2}):(\d{2}) (\d{2}):(\d{2}):(\d{2})(.*)$")
OFF_RE = re.compile(r"([+-])(\d{2}):(\d{2})$")

# Grupy (exiftool -G1), których daty edytujemy. GPS celowo pominięte — czas z satelitów jest prawdziwy.
EDITABLE_GROUP_RE = re.compile(r"^(IFD0|ExifIFD|XMP-[\w-]+|QuickTime|Track\d+|Keys|UserData|ItemList|PNG)$")
# Grupy, w których QuickTime trzyma czas w UTC (bez strefy w wartości)
UTC_GROUP_RE = re.compile(r"^(QuickTime|Track\d+)$")

# Kolejność jak w Immichu: najpierw data wykonania, potem utworzenia, na końcu data pliku
MAIN_PRIORITY = [
    "ExifIFD:DateTimeOriginal",
    "XMP-exif:DateTimeOriginal",
    "Keys:CreationDate",
    "UserData:DateTimeOriginal",
    "ExifIFD:CreateDate",
    "XMP-xmp:CreateDate",
    "XMP-photoshop:DateCreated",
    "QuickTime:CreateDate",
    "Track1:MediaCreateDate",
    "IFD0:ModifyDate",
]

EPOCH = datetime(1970, 1, 1)
MS_MIN, MS_HOUR, MS_DAY = 60_000, 3_600_000, 86_400_000


def is_zero(v) -> bool:
    return str(v).startswith("0000:00:00")


def naive_ms(y: int, mo: int, d: int, h: int = 0, mi: int = 0, s: int = 0) -> int:
    return calendar.timegm((y, mo, d, h, mi, s, 0, 0, 0)) * 1000


def to_dt(ms: int) -> datetime:
    """ms (naive albo epoch) → datetime bez strefy, także przed 1970 r."""
    return EPOCH + timedelta(milliseconds=ms)


def parse(v) -> tuple[int, str] | None:
    """'2024:05:12 14:30:00.123+02:00' → (naive ms, '.123+02:00')"""
    m = DATE_RE.match(str(v).strip())
    if not m:
        return None
    y, mo, d, h, mi, s = (int(x) for x in m.groups()[:6])
    if not (1 <= mo <= 12 and 1 <= d <= 31):
        return None
    try:
        return naive_ms(y, mo, d, h, mi, s), m.group(7)
    except (ValueError, OverflowError):
        return None


def fmt_naive(ms: int) -> str:
    return to_dt(ms).strftime("%Y:%m:%d %H:%M:%S")


# --- strefa czasowa komputera ------------------------------------------------------------------
# Historyczne reguły z bazy IANA (jak Immich i przeglądarki). Windows stosuje dzisiejsze reguły
# czasu letniego do wszystkich lat, a np. w Polsce do 1995 r. czas letni kończył się we wrześniu.

def _zone():
    try:
        import tzlocal
        return tzlocal.get_localzone()
    except Exception:  # brak pakietu albo nierozpoznana strefa → reguły Windows
        return None


LOCAL_TZ = _zone()


def _local_offset_min(epoch: int) -> int:
    if LOCAL_TZ is not None:
        utc = (EPOCH + timedelta(milliseconds=epoch)).replace(tzinfo=timezone.utc)
        return int(utc.astimezone(LOCAL_TZ).utcoffset().total_seconds()) // 60
    try:
        return time.localtime(epoch // 1000).tm_gmtoff // 60
    except (OSError, OverflowError, ValueError):  # Windows: daty sprzed 1970 r.
        return time.localtime(0).tm_gmtoff // 60


def naive_local_to_epoch(naive: int) -> int:
    """Czas ścienny komputera → chwila, jak `new Date(r, m, d, g, min, s)` w JS: godzina powtórzona przy
    zmianie czasu → pierwsze wystąpienie, godzina nieistniejąca (przestawienie zegara) → przesunięta w przód."""
    if LOCAL_TZ is not None:
        off = to_dt(naive).replace(tzinfo=LOCAL_TZ, fold=0).utcoffset()
        return naive - int(off.total_seconds()) * 1000
    off = _local_offset_min(naive)
    off = _local_offset_min(naive - off * MS_MIN)
    return naive - off * MS_MIN


def epoch_to_naive_local(epoch: int) -> int:
    return epoch + _local_offset_min(epoch) * MS_MIN


def local_offset_string(epoch: int) -> str:
    off = _local_offset_min(epoch)
    sign = "+" if off >= 0 else "-"
    return f"{sign}{abs(off) // 60:02d}:{abs(off) % 60:02d}"


def exif_date_with_offset(epoch: int) -> str:
    """Chwila → '2024:05:12 14:30:00+02:00' w strefie komputera (dla FileModifyDate)."""
    return fmt_naive(epoch_to_naive_local(epoch)) + local_offset_string(epoch)


def _offset_ms(rest: str) -> int | None:
    m = OFF_RE.search(rest)
    if not m:
        return None
    return (-1 if m.group(1) == "-" else 1) * (int(m.group(2)) * 60 + int(m.group(3))) * MS_MIN


# --- odczyt ------------------------------------------------------------------------------------

def extract_date_tags(rec: dict) -> dict:
    """Edytowalne tagi dat z rekordu exiftool."""
    tags = {}
    for key, val in rec.items():
        group = key.split(":")[0]
        if not EDITABLE_GROUP_RE.match(group) or not isinstance(val, str):
            continue
        if parse(val) or is_zero(val):
            tags[key] = val
    return tags


def extract_offset_tags(rec: dict) -> dict:
    """Strefy czasowe z EXIF (OffsetTime, OffsetTimeOriginal, OffsetTimeDigitized)."""
    out = {}
    for k, v in rec.items():
        if re.match(r"^(ExifIFD|XMP-[\w-]+):OffsetTime(Original|Digitized)?$", k) and \
                re.match(r"^[+-]\d{2}:\d{2}$", str(v)):
            out[k] = str(v)
    return out


def main_date(date_tags: dict, rec: dict) -> dict | None:
    """Data główna: {tag, local (naive ms), ts (epoch ms), fromFile}."""
    order = MAIN_PRIORITY + [t for t in date_tags if t not in MAIN_PRIORITY]
    for tag in order:
        v = date_tags.get(tag)
        if not v or is_zero(v):
            continue
        p = parse(v)
        if not p:
            continue
        naive, rest = p
        if UTC_GROUP_RE.match(tag.split(":")[0]):
            # wartość w UTC → czas lokalny komputera
            return {"tag": tag, "local": epoch_to_naive_local(naive), "ts": naive, "fromFile": False}
        off = _offset_ms(rest)
        ts = naive - off if off is not None else naive_local_to_epoch(naive)
        return {"tag": tag, "local": naive, "ts": ts, "fromFile": False}
    fm = rec.get("System:FileModifyDate")
    p = parse(fm) if fm else None
    if p:
        naive, rest = p
        off = _offset_ms(rest)
        ts = naive - off if off is not None else naive_local_to_epoch(naive)
        return {"tag": "System:FileModifyDate", "local": epoch_to_naive_local(ts), "ts": ts, "fromFile": True}
    return None


# --- zmiany ------------------------------------------------------------------------------------

def _replace_offset(rest: str, fn) -> str:
    return OFF_RE.sub(lambda m: fn(m.group(0)), rest)


def _add_video_zone(item: dict, out: list, target_naive: int, epoch: int) -> None:
    """Film bez Keys:CreationDate ma daty tylko w UTC bez strefy — Immich pokazałby je jako czas UTC
    (np. 30.11 23:00 zamiast 1.12 00:00). Dopisujemy CreationDate ze strefą, jak robi iPhone;
    Immich czyta je przed CreateDate."""
    if item["kind"] != "video" or item["dates"].get("Keys:CreationDate"):
        return
    out.append({"tag": "Keys:CreationDate", "before": None,
                "after": fmt_naive(target_naive) + local_offset_string(epoch)})


def retarget(item: dict, target_naive: int) -> list:
    """Przeniesienie pliku na nowy czas ścienny. Tagi lokalne przesuwamy o różnicę czasu ściennego,
    tagi UTC (QuickTime) o różnicę rzeczywistą — zmiana czasu letni/zimowy między starą a nową datą
    nie przesuwa godziny. Strefy równe dawnej strefie komputera zmieniamy na strefę dla nowej daty."""
    m = item["main"]
    d_naive = target_naive - m["local"]
    new_epoch = naive_local_to_epoch(target_naive)
    d_epoch = new_epoch - m["ts"]
    old_off, new_off = local_offset_string(m["ts"]), local_offset_string(new_epoch)

    def fix_off(s: str) -> str:
        return new_off if old_off != new_off and s == old_off else s

    out = []
    for tag, v in item["dates"].items():
        if is_zero(v):
            continue
        p = parse(v)
        if not p:
            continue
        naive, rest = p
        if UTC_GROUP_RE.match(tag.split(":")[0]):
            nv = fmt_naive(naive + d_epoch) + rest
        else:
            nv = fmt_naive(naive + d_naive) + _replace_offset(rest, fix_off)
        if nv != v:
            out.append({"tag": tag, "before": v, "after": nv})
    for tag, v in (item.get("offsets") or {}).items():
        nv = fix_off(v)
        if nv != v:
            out.append({"tag": tag, "before": v, "after": nv})
    _add_video_zone(item, out, target_naive, new_epoch)
    return out


def shift_changes(item: dict, seconds: int) -> list:
    m = item.get("main")
    if not m or m["fromFile"]:
        return []
    return retarget(item, m["local"] + seconds * 1000)


def create_changes(item: dict, target_naive: int) -> list:
    """Plik bez dat w metadanych (albo same zera): tworzymy podstawowe tagi."""
    epoch = naive_local_to_epoch(target_naive)
    local = fmt_naive(target_naive)

    def before(t):
        return item["dates"].get(t)

    if item["kind"] == "video":
        utc = fmt_naive(epoch)
        return [
            {"tag": "QuickTime:CreateDate", "before": before("QuickTime:CreateDate"), "after": utc},
            {"tag": "Track1:MediaCreateDate", "before": before("Track1:MediaCreateDate"), "after": utc},
            {"tag": "Track1:TrackCreateDate", "before": before("Track1:TrackCreateDate"), "after": utc},
            {"tag": "Keys:CreationDate", "before": before("Keys:CreationDate"),
             "after": local + local_offset_string(epoch)},
        ]
    return [
        {"tag": "ExifIFD:DateTimeOriginal", "before": before("ExifIFD:DateTimeOriginal"), "after": local},
        {"tag": "ExifIFD:CreateDate", "before": before("ExifIFD:CreateDate"), "after": local},
    ]


def set_changes(item: dict, target_naive: int) -> list:
    """Ustawienie dokładnej daty: każde pole dostaje tę samą chwilę (QuickTime w UTC, reszta czas
    lokalny ze strefą komputera dla tej daty); ułamki sekund zostają."""
    m = item.get("main")
    if not m or m["fromFile"]:
        return create_changes(item, target_naive)
    epoch = naive_local_to_epoch(target_naive)
    off = local_offset_string(epoch)
    out = []
    for tag, v in item["dates"].items():
        if is_zero(v):
            continue
        p = parse(v)
        if not p:
            continue
        _, rest = p
        if UTC_GROUP_RE.match(tag.split(":")[0]):
            nv = fmt_naive(epoch) + rest
        else:
            nv = fmt_naive(target_naive) + _replace_offset(rest, lambda _s: off)
        if nv != v:
            out.append({"tag": tag, "before": v, "after": nv})
    for tag, v in (item.get("offsets") or {}).items():
        if v != off:
            out.append({"tag": tag, "before": v, "after": off})
    _add_video_zone(item, out, target_naive, epoch)
    return out


def parse_input(s) -> int | None:
    """'2024-05-12T14:30:05' / '2024-05-12 14:30' → naive ms"""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?", str(s or "").strip())
    if not m:
        return None
    try:
        return naive_ms(int(m[1]), int(m[2]), int(m[3]), int(m[4]), int(m[5]), int(m[6] or 0))
    except (ValueError, OverflowError):
        return None


def _valid_ymd(y: int, mo: int, d: int) -> bool:
    return 1900 <= y <= 2100 and 1 <= mo <= 12 and 1 <= d <= 31


FN_FULL = re.compile(r"(?<!\d)((?:19|20)\d{2})[-_.]?(\d{2})[-_.]?(\d{2})[ _\-T.]{0,3}(\d{2})[-_.:h]?(\d{2})[-_.:m]?(\d{2})(?!\d{4})")
FN_DATE = re.compile(r"(?<!\d)((?:19|20)\d{2})[-_.]?(\d{2})[-_.]?(\d{2})(?!\d)")


def from_filename(name: str, current_local: int | None = None) -> dict | None:
    """Data z nazwy: IMG_20230512_143000, VID-20230512-WA0001, PXL_20230512_143000123, 2023-05-12 14.30.00…"""
    base = re.sub(r"\.[^.]+$", "", name)
    m = FN_FULL.search(base)
    if m:
        y, mo, d, h, mi, s = (int(x) for x in m.groups())
        if _valid_ymd(y, mo, d) and h < 24 and mi < 60 and s < 60:
            try:
                return {"naive": naive_ms(y, mo, d, h, mi, s), "withTime": True}
            except ValueError:
                pass
    m = FN_DATE.search(base)
    if m:
        y, mo, d = (int(x) for x in m.groups())
        if _valid_ymd(y, mo, d):
            # bez godziny: zostawiamy obecną godzinę, a gdy jej brak — 12:00
            h, mi, s = 12, 0, 0
            if current_local is not None:
                cur = to_dt(current_local)
                h, mi, s = cur.hour, cur.minute, cur.second
            try:
                return {"naive": naive_ms(y, mo, d, h, mi, s), "withTime": False}
            except ValueError:
                pass
    return None
