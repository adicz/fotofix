"""Wykrywanie podejrzanych dat. Tylko odczyt — zwraca listę znalezisk; poprawki robi się ręcznie
istniejącymi operacjami (przesunięcie, ustawienie, data z nazwy)."""

from __future__ import annotations

import bisect
import math
import os
import re
import time
from collections import defaultdict

from . import dates

MIN, HOUR, DAY = 60_000, 3_600_000, 86_400_000
# Dopasowanie do telefonów tylko w skali zegara (strefa, czas letni, dryf, zły dzień). Większe
# przesunięcie dawało fałszywe alarmy, gdy aparat i telefon robiły zdjęcia w różne dni; zły rok czy
# miesiąc wychwytują „rok folderu” i „odstające”.
MAX_PHONE_SHIFT = 26 * HOUR
PHONE_RE = re.compile(r"iPhone|iPad|Pixel|\bSM-|Galaxy|Redmi|Xiaomi|\bMi \d|POCO|HUAWEI|HONOR|OnePlus|\bmoto|"
                      r"Nokia \d|OPPO|vivo|realme|\bLG-|Xperia|Lenovo", re.I)


def median(a):
    s = sorted(a)
    n = len(s)
    if not n:
        return None
    return s[(n - 1) // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def has_date(it) -> bool:
    return bool(it.get("main")) and not it["main"]["fromFile"]


def is_phone(it) -> bool:
    return bool(PHONE_RE.search(it.get("model") or ""))


def zone_known(it) -> bool:
    """Czy czas bezwzględny pliku jest pewny (strefa zapisana w pliku albo pole UTC)."""
    return bool(it.get("offsets")) or bool(re.match(r"^(QuickTime|Track\d+):", (it.get("main") or {}).get("tag", "")))


def fmt_shift(ms: float) -> str:
    s = round(abs(ms) / 1000)
    d, h, m = s // 86400, (s % 86400) // 3600, round((s % 3600) / 60)
    parts = []
    if d:
        parts.append(f"{d} d")
    if h:
        parts.append(f"{h} h")
    if m or not parts:
        parts.append(f"{m} min")
    return ("−" if ms < 0 else "+") + " ".join(parts)


def ymd(it) -> str:
    return dates.fmt_naive(it["main"]["local"])[:10].replace(":", "-")


def ymd_ts(ts) -> str:
    return dates.to_dt(int(ts)).strftime("%Y-%m-%d")


def label(it) -> str:
    return it.get("model") or "nieznany aparat"


def shift_suggestion(ms: float) -> dict:
    return {"type": "shift", "seconds": round(ms / 60_000) * 60}


# 1. Zegar aparatu względem czasu z satelitów GPS (GPSDateTime jest w UTC)
def gps_clock(items):
    by_model = defaultdict(list)
    for it in items:
        if has_date(it) and it.get("gpsUtc") is not None:
            by_model[label(it)].append((it, it["main"]["ts"] - it["gpsUtc"]))
    out = []
    for model, lst in by_model.items():
        md = median([d for _, d in lst])
        if abs(md) < 3 * MIN:
            continue
        close = [(it, d) for it, d in lst if abs(d - md) < 10 * MIN]
        if len(close) < max(1, len(lst) * 0.5):
            continue
        whole_hours = abs(md - round(md / HOUR) * HOUR) < 3 * MIN and abs(md) <= 14 * HOUR
        known = all(zone_known(it) for it, _ in close)
        ids = [it["id"] for it, _ in close]
        # pełne godziny bez zapisanej strefy = najpewniej inna strefa czasowa (wyjazd) — tylko informacja
        if whole_hours and not known:
            out.append({"kind": "gpsZone", "severity": "low", "title": f"{model}: czas inny niż GPS o {fmt_shift(md)}",
                        "detail": "Różnica to pełne godziny, więc to raczej inna strefa czasowa (zdjęcia z zagranicy albo "
                                  "aparat ustawiony na UTC). Jeśli zdjęcia są z Polski, aparat miał źle ustawioną strefę — "
                                  f"przesuń o {fmt_shift(-md)}.",
                        "ids": ids, "suggestion": shift_suggestion(-md)})
        else:
            out.append({"kind": "gpsClock", "severity": "high",
                        "title": f"{model}: zegar przesunięty o {fmt_shift(md)} (wg GPS)",
                        "detail": f"Porównanie daty zdjęcia z czasem z satelitów GPS w {len(close)} plikach. Poprawka: "
                                  f"przesunięcie o {fmt_shift(-md)}. Dotyczy tylko plików z GPS — pozostałe z tego aparatu "
                                  "z tej samej sesji zwykle mają ten sam błąd.",
                        "ids": ids, "suggestion": shift_suggestion(-md), "extendModel": model})
    return out


# 2. Aparat przesunięty względem telefonów (telefony biorą czas z sieci). Szukamy przesunięcia,
# przy którym zdjęcia z aparatu najlepiej „wpasowują się” między zdjęcia z telefonów.
def camera_vs_phones(items):
    ref = sorted(it["main"]["ts"] for it in items if has_date(it) and is_phone(it))
    if len(ref) < 5:
        return []

    def near(t, w):
        i = bisect.bisect_left(ref, t - w)
        return i < len(ref) and ref[i] <= t + w

    w = 5 * MIN  # to samo ujęcie z aparatu i telefonu dzieli zwykle kilka minut
    by_model = defaultdict(list)
    for it in items:
        if has_date(it) and not is_phone(it) and it.get("model"):
            by_model[it["model"]].append(it)
    out = []
    for model, lst in by_model.items():
        if len(lst) < 5:
            continue
        ts = [i["main"]["ts"] for i in lst]

        def score(s):
            return sum(1 for t in ts if near(t + s, w))

        # histogram różnic aparat→telefon (koszyki 10 min), próbkowanie przy dużych zbiorach
        hist = defaultdict(int)
        step_a, step_b = max(1, len(ts) // 300), max(1, len(ref) // 300)
        for i in range(0, len(ts), step_a):
            for j in range(0, len(ref), step_b):
                d = ref[j] - ts[i]
                if abs(d) > MAX_PHONE_SHIFT:
                    continue
                hist[_js_round(d / (10 * MIN))] += 1
        top = sorted(hist.items(), key=lambda kv: -kv[1])[:20]
        base = score(0)
        best_s, best_n = 0, base
        for b, _ in top:
            # doprecyzowanie: mediana różnic do najbliższego zdjęcia z telefonu przy tym przesunięciu
            s0 = b * 10 * MIN
            ds = []
            for t in ts:
                k = bisect.bisect_left(ref, t + s0)
                cand = [ref[x] - t for x in (k - 1, k) if 0 <= x < len(ref)]
                if cand:
                    c = min(cand, key=lambda x: abs(x - s0))
                    if abs(c - s0) < 10 * MIN:
                        ds.append(c)
            s = median(ds) if ds else s0
            n = score(s)
            if n > best_n:
                best_s, best_n = s, n
        if abs(best_s) < 20 * MIN or abs(best_s) > MAX_PHONE_SHIFT:
            continue
        if best_n < max(4, len(ts) * 0.4) or best_n < base * 2 + 2:
            continue
        # poprawka dotyczy sesji, w której przesunięcie się potwierdziło (±1 dzień), a nie np. zdjęć po resecie zegara
        hit = [i["main"]["ts"] for i in lst if near(i["main"]["ts"] + best_s, w)]
        lo, hi = min(hit) - DAY, max(hit) + DAY
        session = [i for i in lst if lo <= i["main"]["ts"] <= hi]
        out.append({"kind": "cameraVsPhones", "severity": "high",
                    "title": f"{model}: zegar przesunięty o ok. {fmt_shift(-best_s)} względem telefonów",
                    "detail": f"Po przesunięciu o {fmt_shift(best_s)} {best_n} z {len(session)} zdjęć z tej sesji wypada "
                              f"tuż obok zdjęć z telefonów (bez przesunięcia: {base}). To szacunek — sprawdź na kilku "
                              "zdjęciach tej samej sceny i ewentualnie dopasuj „Ustaw datę → synchronizacja zegara aparatu”.",
                    "ids": [i["id"] for i in session], "suggestion": shift_suggestion(best_s)})
    return out


def _js_round(x: float) -> int:
    """Math.round z JS (połówki w górę), a nie bankierskie zaokrąglanie Pythona."""
    return math.floor(x + 0.5)


# 3. Rok w nazwie folderu ('97 Kaseta VHS, 2024-07 Wakacje, Wesele 2019) a data plików
def year_of(seg: str) -> int | None:
    m = re.search(r"(?<!\d)((?:19|20)\d{2})(?!\d)", seg)
    if m:
        return int(m.group(1))
    m = re.match(r"^['’`](\d{2})(?!\d)", seg.strip())
    if m:
        y = int(m.group(1))
        return 1900 + y if y > time.localtime().tm_year % 100 else 2000 + y
    return None


def folder_year(items, root_name, skip):
    groups = {}
    for it in items:
        segs = [root_name, *(re.split(r"[\\/]", it["dir"]) if it["dir"] else [])]
        y = folder = None
        for k in range(len(segs) - 1, -1, -1):
            y = year_of(segs[k])
            if y is not None:
                folder = os.sep.join(segs[1:k + 1]) or root_name
                break
        if y is None:
            continue
        g = groups.setdefault(f"{folder}|{y}", {"folder": folder, "y": y, "bad": [], "total": 0})
        g["total"] += 1
        if not has_date(it) or it["id"] in skip:  # brak daty zgłasza osobny detektor
            continue
        frm = dates.naive_ms(y, 1, 1) - 31 * DAY
        to = dates.naive_ms(y + 1, 1, 1) + 31 * DAY
        if not (frm <= it["main"]["local"] < to):
            g["bad"].append(it)
    out = []
    for g in groups.values():
        if not g["bad"]:
            continue
        years = sorted({dates.to_dt(i["main"]["local"]).year for i in g["bad"]})
        all_bad = len(g["bad"]) == g["total"]
        out.append({"kind": "folderYear", "severity": "high" if all_bad else "medium",
                    "title": f"„{g['folder']}”: {len(g['bad'])} z {g['total']} plików spoza roku {g['y']}",
                    "detail": f"Daty w plikach: {', '.join(map(str, years[:6]))}{'…' if len(years) > 6 else ''}. " +
                              ("Wszystkie pliki mają inny rok niż folder — typowe dla skanów i zgranych kaset (data "
                               "zgrania zamiast nagrania)." if all_bad else
                               "Może to być źle ustawiony aparat albo plik wrzucony do złego folderu."),
                    "ids": [i["id"] for i in g["bad"]], "suggestion": None})
    return out


# 4. Daty „fabryczne” (reset zegara), z przyszłości, sprzed epoki aparatów cyfrowych
def default_dates(items, skip):
    reset, future, early = [], [], []
    now = int(time.time() * 1000)
    for it in items:
        if not has_date(it) or it["id"] in skip:
            continue
        d = dates.to_dt(it["main"]["local"])
        if it["main"]["ts"] > now + DAY:
            future.append(it)
        elif d.month == 1 and d.day == 1 and d.hour == 0 and it.get("model"):
            reset.append(it)
        elif d.year < 1995 and it.get("model") and not re.search(r"scan", it["model"], re.I):
            early.append(it)
    out = []
    if reset:
        out.append({"kind": "resetDate", "severity": "high", "title": f"{len(reset)} plików z datą 1 stycznia, tuż po północy",
                    "detail": "Typowa data po resecie zegara aparatu (np. 2000-01-01 00:00 po wymianie baterii).",
                    "ids": [i["id"] for i in reset], "suggestion": None})
    if future:
        out.append({"kind": "future", "severity": "high", "title": f"{len(future)} plików z datą z przyszłości",
                    "detail": "Zegar aparatu ustawiony za daleko w przód.", "ids": [i["id"] for i in future],
                    "suggestion": None})
    if early:
        out.append({"kind": "early", "severity": "medium", "title": f"{len(early)} plików z aparatu cyfrowego sprzed 1995 r.",
                    "detail": "Aparat cyfrowy z tak wczesną datą to zwykle nieustawiony zegar.",
                    "ids": [i["id"] for i in early], "suggestion": None})
    return out


# 5. Pliki daleko od reszty swojego folderu
def folder_outliers(items, skip):
    by_dir = defaultdict(list)
    for it in items:
        if has_date(it):
            by_dir[it["dir"]].append(it)
    out = []
    for d, lst in by_dir.items():
        if len(lst) < 8:
            continue
        ts = sorted(i["main"]["ts"] for i in lst)
        p10 = ts[int(len(ts) * 0.1)]
        p90 = ts[-(-len(ts) * 9 // 10) - 1]
        margin = max(30 * DAY, 3 * (p90 - p10))
        bad = [i for i in lst if i["id"] not in skip and (i["main"]["ts"] < p10 - margin or i["main"]["ts"] > p90 + margin)]
        if not bad or len(bad) > len(lst) * 0.25:
            continue
        sample = ", ".join(f"{i['name']} ({ymd(i)})" for i in bad[:5])
        out.append({"kind": "outlier", "severity": "medium",
                    "title": f"„{d or '(główny folder)'}”: {len(bad)} plików daleko od reszty",
                    "detail": f"Większość plików folderu: {ymd_ts(p10)} … {ymd_ts(p90)}. Odstające: {sample}"
                              f"{'…' if len(bad) > 5 else ''}.",
                    "ids": [i["id"] for i in bad], "suggestion": None})
    return out


# 6. Data w nazwie pliku niezgodna z metadanymi
def filename_mismatch(items, skip):
    bad = []
    for it in items:
        if not has_date(it) or it["id"] in skip:
            continue
        f = dates.from_filename(it["name"], it["main"]["local"])
        if not f:
            continue
        diff = abs(f["naive"] - it["main"]["local"])
        # nazwy z czasem UTC (np. Pixel) różnią się o pełne godziny — to nie błąd
        hourly = abs(diff - round(diff / HOUR) * HOUR) < 2 * MIN and diff <= 14 * HOUR
        if (diff > 10 * MIN and not hourly) if f["withTime"] else diff > 36 * HOUR:
            bad.append(it)
    if not bad:
        return []
    sample = ", ".join(f"{i['name']} → {ymd(i)}" for i in bad[:3])
    return [{"kind": "filename", "severity": "medium", "title": f"{len(bad)} plików z inną datą w nazwie niż w metadanych",
             "detail": f"Np. {sample}. Zwykle prawdziwa jest data z nazwy (komunikatory, kopie z telefonu) — sprawdź "
                       "podgląd „Data z nazwy pliku”.",
             "ids": [i["id"] for i in bad], "suggestion": {"type": "filename"}}]


# 7. Numeracja aparatu (DSC_0101, IMG_0102…) rośnie, a data się cofa
def sequence_jumps(items, skip):
    groups = defaultdict(list)
    for it in items:
        if not has_date(it) or dates.from_filename(it["name"]):
            continue
        m = re.match(r"^(.*?)(\d{3,})(?:\.[^.]+)$", it["name"])
        if not m:
            continue
        groups[f"{it['dir']}|{m.group(1)}|{it.get('model') or ''}"].append((it, int(m.group(2))))
    out = []
    for lst in groups.values():
        if len(lst) < 4:
            continue
        lst.sort(key=lambda x: x[1])
        bad = []
        max_ts = lst[0][0]["main"]["ts"]
        for k in range(1, len(lst)):
            it, n = lst[k]
            if n - lst[k - 1][1] > 50:  # przerwa w numeracji — nowa seria
                max_ts = it["main"]["ts"]
                continue
            if it["main"]["ts"] < max_ts - HOUR:
                if it["id"] not in skip and it not in bad:
                    bad.append(it)
            else:
                max_ts = max(max_ts, it["main"]["ts"])
        if not bad:
            continue
        pattern = re.sub(r"\d{3,}(\.[^.]+)$", r"…\1", bad[0]["name"])
        sample = ", ".join(f"{i['name']} ({ymd(i)})" for i in bad[:3])
        out.append({"kind": "sequence", "severity": "medium",
                    "title": f"{pattern}: data cofa się mimo rosnącej numeracji ({len(bad)})",
                    "detail": "Pliki mają kolejne numery, ale wcześniejszą datę niż poprzednie — zegar aparatu był "
                              f"przestawiany w trakcie. Np. {sample}.",
                    "ids": [i["id"] for i in bad], "suggestion": None})
    return out


# 8. Brak daty w metadanych
def no_date(items):
    bad = [i for i in items if not has_date(i)]
    if not bad:
        return []
    return [{"kind": "nodate", "severity": "low", "title": f"{len(bad)} plików bez daty w metadanych",
             "detail": "Immich weźmie datę pliku (kopiowania), czyli przypadkową. Ustaw datę albo weź ją z nazwy pliku.",
             "ids": [i["id"] for i in bad], "suggestion": None}]


SEV = {"high": 0, "medium": 1, "low": 2}


def analyze(items, root_name):
    # od najbardziej konkretnych; plik trafia tylko do pierwszej pasującej grupy
    out, skip = [], set()

    def add(lst):
        for f in lst:
            out.append(f)
            skip.update(f["ids"])

    add(gps_clock(items))
    cvp = []
    for f in camera_vs_phones(items):
        f["ids"] = [i for i in f["ids"] if i not in skip]
        if f["ids"]:
            cvp.append(f)
    add(cvp)
    for fn in (default_dates, filename_mismatch, sequence_jumps):
        add(fn(items, skip))
    add(folder_year(items, root_name, skip))
    add(folder_outliers(items, skip))
    add(no_date(items))
    # GPS pokazuje błąd tylko dla plików z GPS — dołóż resztę plików tego aparatu z tych samych dni
    by_id = {i["id"]: i for i in items}
    for f in out:
        model = f.pop("extendModel", None)
        if not model:
            continue
        days = {ymd(by_id[i]) for i in f["ids"]}
        ids = set(f["ids"])
        f["related"] = [i["id"] for i in items
                        if has_date(i) and label(i) == model and i["id"] not in ids and ymd(i) in days]
    return sorted(out, key=lambda f: (SEV[f["severity"]], -len(f["ids"])))

