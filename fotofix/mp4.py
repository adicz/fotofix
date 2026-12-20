"""MP4/MOV bez exiftool: szybka zmiana dat w samym nagłówku i czas GPS z nagrań GoPro.

Film to kilka „atomów”: ftyp, mdat (obraz i dźwięk — gigabajty) i moov (nagłówek — do kilku MB).
Wszystkie daty są w moov, więc do ich zmiany nie trzeba przepisywać mdat:
- gdy nowy nagłówek ma tę samą długość, podmieniamy tylko różniące się bajty,
- gdy jest dłuższy (dopisana data ze strefą), nowy dopisujemy na końcu pliku, a stary oznaczamy jako wolne
  miejsce („free”). mdat się nie rusza, więc pozycje klatek zapisane w moov dalej się zgadzają."""

from __future__ import annotations

import os
import re
import statistics
import struct
from datetime import datetime, timedelta

from . import dates

EPOCH_1904 = 2_082_844_800  # sekundy między 1904-01-01 (QuickTime) a 1970-01-01
MAX_MOOV = 256 * 1024 * 1024
CREATION_KEY = b"com.apple.quicktime.creationdate"
CREATION_TAG = "Keys:CreationDate"
FIXED_RE = re.compile(r"^(?:QuickTime:(Create|Modify)Date|Track(\d+):(Track|Media)(Create|Modify)Date)$")
GPMF_CONTAINERS = {b"DEVC", b"STRM"}


class Mp4Error(Exception):
    pass


# --- atomy -------------------------------------------------------------------------------------

def _top_atoms(f, size: int) -> list[tuple[int, int, bytes]]:
    """Atomy najwyższego poziomu: (pozycja, długość, typ)."""
    out, pos = [], 0
    while pos < size:
        f.seek(pos)
        head = f.read(16)
        if len(head) < 8:
            raise Mp4Error("nietypowa budowa pliku (dane za ostatnim atomem)")
        n, t = struct.unpack(">I4s", head[:8])
        if n == 1 and len(head) == 16:
            n = struct.unpack(">Q", head[8:])[0]
        if n < 8 or pos + n > size:
            raise Mp4Error("nietypowa budowa pliku (niepełny albo uszkodzony atom)")
        out.append((pos, n, t))
        pos += n
    return out


def _children(buf, start: int, end: int) -> list[tuple[int, int, bytes]]:
    out, pos = [], start
    while pos + 8 <= end:
        n, t = struct.unpack_from(">I4s", buf, pos)
        if n < 8 or pos + n > end:
            break
        out.append((pos, n, t))
        pos += n
    return out


def _find(buf, start: int, end: int, *path: bytes) -> tuple[int, int] | None:
    """Atom o danej ścieżce: (początek, koniec) razem z 8-bajtowym nagłówkiem."""
    for p in path:
        hit = next(((pos, pos + n) for pos, n, t in _children(buf, start, end) if t == p), None)
        if not hit:
            return None
        start, end = hit[0] + 8, hit[1]
    return hit


def _read_moov(f, size: int) -> tuple[int, bytearray, list]:
    atoms = _top_atoms(f, size)
    if any(t == b"moof" for _, _, t in atoms):
        raise Mp4Error("film podzielony na fragmenty (fMP4)")
    moovs = [(p, n) for p, n, t in atoms if t == b"moov"]
    # dwa nagłówki zostają po zaniku zasilania w trakcie edit_dates — obowiązuje nowszy, na końcu pliku
    if not moovs or (len(moovs) > 1 and atoms[-1][2] != b"moov") or moovs[-1][1] > MAX_MOOV:
        raise Mp4Error("brak jednoznacznego nagłówka filmu (moov)")
    pos, n = moovs[-1]
    f.seek(pos)
    buf = bytearray(f.read(n))
    if len(buf) != n or struct.unpack_from(">I", buf)[0] != n:
        raise Mp4Error("nie udało się odczytać nagłówka filmu")
    return pos, buf, atoms


# --- szybka zmiana dat -------------------------------------------------------------------------

def can_edit(ext: str, changes: list) -> bool:
    return ext in ("mp4", "mov", "m4v", "3gp", "3g2") and bool(changes) and \
        all(c["tag"] == CREATION_TAG or FIXED_RE.match(c["tag"]) for c in changes)


def _set_fixed(moov: bytearray, tag: str, value: str | None) -> None:
    m = FIXED_RE.match(tag)
    modify = "Modify" in (m.group(1), m.group(4))
    if m.group(2):
        traks = [(p, p + n) for p, n, t in _children(moov, 8, len(moov)) if t == b"trak"]
        k = int(m.group(2)) - 1
        if k >= len(traks):
            raise Mp4Error(f"brak ścieżki dla {tag}")
        path = (b"tkhd",) if m.group(3) == "Track" else (b"mdia", b"mdhd")
        hit = _find(moov, traks[k][0] + 8, traks[k][1], *path)
    else:
        hit = _find(moov, 8, len(moov), b"mvhd")
    if not hit:
        raise Mp4Error(f"brak pola {tag}")
    sec = 0
    if value is not None and not dates.is_zero(value):
        p = dates.parse(value)
        if not p:
            raise Mp4Error(f"niepoprawna data {value}")
        sec = p[0] // 1000 + EPOCH_1904
    version = moov[hit[0] + 8]
    width, fmt = (8, ">Q") if version == 1 else (4, ">I")
    if not 0 <= sec < 1 << (8 * width):
        raise Mp4Error(f"data {value} nie mieści się w polu {tag}")
    struct.pack_into(fmt, moov, hit[0] + 12 + (width if modify else 0), sec)


def _atom(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I4s", len(body) + 8, kind) + body


def _set_creation(moov: bytearray, value: str | None) -> bytearray:
    """Keys:CreationDate (data ze strefą, jak w iPhonie) w moov/meta."""
    data = None
    if value is not None:
        p = dates.parse(value)
        if not p:
            raise Mp4Error(f"niepoprawna data {value}")
        text = dates.fmt_naive(p[0]).replace(":", "-", 2).replace(" ", "T") + p[1].replace(":", "")
        data = _atom(b"data", struct.pack(">II", 1, 0) + text.encode("ascii"))
    keys, items = [], {}
    meta = _find(moov, 8, len(moov), b"meta")
    others = b""
    hdlr = _atom(b"hdlr", bytes(8) + b"mdta" + bytes(12))
    if meta:
        s = meta[0] + 8
        for pos, n, t in _children(moov, s, meta[1]):
            raw = bytes(moov[pos:pos + n])
            if t == b"hdlr":
                if raw[16:20] != b"mdta":
                    raise Mp4Error("nietypowe metadane w nagłówku")
                hdlr = raw
            elif t == b"keys":
                keys = [raw[a:a + k] for a, k, _ in _children(raw, 16, len(raw))]
            elif t == b"ilst":
                items = {struct.unpack(">I", k)[0]: raw[a + 8:a + m] for a, m, k in _children(raw, 8, len(raw))}
            else:
                others += raw
        if not keys:
            raise Mp4Error("nietypowe metadane w nagłówku")
    idx = next((i + 1 for i, k in enumerate(keys) if k[8:] == CREATION_KEY), None)
    if data is None:
        if idx is None:
            return moov
        # wpis znika, a następne klucze przesuwają się o jeden numer
        keys.pop(idx - 1)
        items = {k - (k > idx): v for k, v in items.items() if k != idx}
    else:
        if idx is None:
            keys.append(_atom(b"mdta", CREATION_KEY))
            idx = len(keys)
        items[idx] = data
    new = b""
    if keys:
        new = _atom(b"meta", hdlr + _atom(b"keys", struct.pack(">II", 0, len(keys)) + b"".join(keys))
                    + _atom(b"ilst", b"".join(_atom(struct.pack(">I", k), v) for k, v in sorted(items.items()))) + others)
    out = moov[:meta[0]] + new + moov[meta[1]:] if meta else moov + new
    struct.pack_into(">I", out, 0, len(out))
    return out


def _sync(f) -> None:
    f.flush()
    os.fsync(f.fileno())


def edit_dates(path: str, changes: list) -> None:
    """Zapis dat w samym nagłówku. Nowy nagłówek jest w całości na dysku, zanim zacznie obowiązywać,
    więc przerwanie w dowolnym momencie zostawia działający film."""
    with open(path, "r+b") as f:
        size = os.fstat(f.fileno()).st_size
        pos, old, atoms = _read_moov(f, size)
        new = bytearray(old)
        for c in changes:
            if c["tag"] != CREATION_TAG:
                _set_fixed(new, c["tag"], c.get("after"))
        for c in changes:
            if c["tag"] == CREATION_TAG:
                new = _set_creation(new, c.get("after"))
        if new == old:
            raise Mp4Error("brak zmian")
        for p, _, t in atoms:
            if t == b"moov" and p != pos:
                f.seek(p + 4)
                f.write(b"free")
        if len(new) == len(old):
            i = 0
            while i < len(new):
                if new[i] == old[i]:
                    i += 1
                    continue
                j = i
                while j < len(new) and new[j] != old[j]:
                    j += 1
                f.seek(pos + i)
                f.write(new[i:j])
                i = j
            _sync(f)
            return
        try:
            f.seek(size)
            f.write(new[:4] + b"free" + new[8:])
            _sync(f)
        except OSError:
            f.truncate(size)  # np. brak miejsca — plik wraca do poprzedniej postaci
            raise
        f.seek(size + 4)
        f.write(b"moov")
        _sync(f)
        f.seek(pos + 4)
        f.write(b"free")
        _sync(f)


# --- czas GPS z GoPro (ścieżka gpmd) -----------------------------------------------------------

def _gpmf(buf, start: int, end: int):
    """Wpisy GPMF: (klucz, rozmiar elementu, dane), z wchodzeniem do kontenerów."""
    pos = start
    while pos + 8 <= end:
        key, kind, width, count = struct.unpack_from(">4sBBH", buf, pos)
        n = width * count
        if pos + 8 + n > end:
            return
        if kind == 0 and key in GPMF_CONTAINERS:
            yield from _gpmf(buf, pos + 8, pos + 8 + n)
        else:
            yield key, width, buf[pos + 8:pos + 8 + n]
        pos += 8 + (n + 3) // 4 * 4


def gps_from_sample(buf: bytes) -> tuple[int, bool] | None:
    """Próbka GPMF (ok. 1 s nagrania) → (czas UTC w ms, czy była ustalona pozycja)."""
    when, fix = None, 0
    for key, width, data in _gpmf(buf, 0, len(buf)):
        try:
            if key == b"GPSU":  # rrmmddggmmss.sss
                t = datetime.strptime(data[:16].decode("ascii").strip("\0 "), "%y%m%d%H%M%S.%f")
                when = round((t - dates.EPOCH).total_seconds() * 1000)
            elif key == b"GPSF" and len(data) >= 4:
                fix = struct.unpack(">I", data[:4])[0]
            elif key == b"GPS9" and width == 32 and len(data) >= 32:  # nowsze kamery: dni od 2000 r. i ms od północy
                v = struct.unpack(">7i2H", data[:32])
                t = datetime(2000, 1, 1) + timedelta(days=v[5], milliseconds=v[6])
                when, fix = round((t - dates.EPOCH).total_seconds() * 1000), v[8]
        except (ValueError, OverflowError, struct.error):
            continue
    return None if when is None else (when, fix in (2, 3))


def _samples(buf, stbl: tuple[int, int], timescale: int):
    """Próbki ścieżki: (pozycja w pliku, długość, czas od początku w ms)."""
    def table(name):
        hit = _find(buf, stbl[0] + 8, stbl[1], name)
        return hit[0] + 16 if hit else None

    def u32(pos, n):
        return struct.unpack_from(f">{n}I", buf, pos)

    stsz, stsc, stts = table(b"stsz"), table(b"stsc"), table(b"stts")
    stco, co64 = table(b"stco"), table(b"co64")
    if None in (stsz, stsc, stts) or (stco is None and co64 is None):
        return
    fixed, count = u32(stsz - 4, 2)
    sizes = [fixed] * count if fixed else u32(stsz + 4, count)
    base = stco if stco is not None else co64
    n = u32(base - 4, 1)[0]
    chunks = u32(base, n) if stco is not None else struct.unpack_from(f">{n}Q", buf, base)
    runs = [u32(stsc + 12 * i, 2) for i in range(u32(stsc - 4, 1)[0])]
    times = (d for i in range(u32(stts - 4, 1)[0]) for c, d in [u32(stts + 8 * i, 2)] for _ in range(c))
    k = t = r = 0
    for ci, off in enumerate(chunks, 1):
        while r + 1 < len(runs) and ci >= runs[r + 1][0]:
            r += 1
        for _ in range(runs[r][1]):
            if k >= count:
                return
            yield off, sizes[k], t * 1000 // timescale
            off += sizes[k]
            t += next(times, 0)
            k += 1


def gps_start(path: str) -> dict | None:
    """Chwila rozpoczęcia nagrania wg GPS: {ts: ms UTC, fix: czy kamera miała ustaloną pozycję}.
    Czyta nagłówek i po kilka kB na próbkę, nie cały film."""
    with open(path, "rb") as f:
        _, buf, _ = _read_moov(f, os.fstat(f.fileno()).st_size)
        for p, n, t in _children(buf, 8, len(buf)):
            if t != b"trak":
                continue
            stbl = _find(buf, p + 8, p + n, b"mdia", b"minf", b"stbl")
            mdhd = _find(buf, p + 8, p + n, b"mdia", b"mdhd")
            stsd = stbl and _find(buf, stbl[0] + 8, stbl[1], b"stsd")
            if not (mdhd and stsd) or bytes(buf[stsd[0] + 20:stsd[0] + 24]) != b"gpmd":
                continue
            scale = struct.unpack_from(">I", buf, mdhd[0] + (28 if buf[mdhd[0] + 8] == 1 else 20))[0] or 1000
            good, weak = [], []
            for off, size, at in _samples(buf, stbl, scale):
                f.seek(off)
                g = gps_from_sample(f.read(size))
                if not g:
                    continue
                (good if g[1] else weak).append(g[0] - at)
                if len(good) >= 10 or len(good) + len(weak) >= 900:
                    break
            lst = good or weak[:10]
            return {"ts": round(statistics.median(lst)), "fix": bool(good)} if lst else None
    return None
