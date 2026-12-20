# Zmiany

Format: [Keep a Changelog](https://keepachangelog.com/pl/1.1.0/), numeracja: [SemVer](https://semver.org/lang/pl/).
Sekcję wersji wkleja do opisu wydania na GitHubie workflow `wydanie` (`.github/workflows/release.yml`).

## [2.1.0] - 2026-12-20

### Dodane
- Kopiowanie daty z jednego pliku na inne: prawy klik na miniaturze → *Kopiuj datę* / *Wklej datę*
  (Ctrl+C / Ctrl+V); kilka plików dostaje kolejne sekundy, żeby zachować ich kolejność. Tak samo lokalizacja.
- **Data z GPS**: ustawia datę według czasu z satelitów, gdy zegar aparatu był źle ustawiony. Zdjęcia z GPS, filmy GoPro
  (czas początku nagrania ze ścieżki GPMF) i pliki RAW/GPR mające obok zdjęcie o tej samej nazwie.
- **Szybki zapis dat w filmach** MP4/MOV: tylko nagłówek pliku zamiast przepisywania gigabajtów. Sposób zapisu
  wybiera się w podglądzie zmian; cofanie z Historii działa tak samo szybko.
- Pliki GPR (RAW z GoPro): odczyt i zapis metadanych, miniatura ze zdjęcia JPG obok.

### Zmienione
- Pliki tylko do odczytu (MPG, AVI, MTS, MKV, WMV…) bez daty w metadanych: zmiana daty ustawia datę pliku
  (modyfikacji i utworzenia), której Immich wtedy używa; da się ją też cofnąć z Historii.
- Zapis na dysku sieciowym nie jest już blokowany — zostaje tylko ostrzeżenie (pasek u góry i w podglądzie zmian).
- Znacznik „RO” na miniaturach to teraz „tylko odczyt”, z podpowiedzią, czemu pliku nie da się zmienić.

## [2.0.0] - 2026-12-05

Pierwsze publiczne wydanie. Wersja 1.x (Node.js, używana tylko lokalnie) została przepisana na Pythona.

### Dodane
- Okno programu (pywebview / WebView2) z ikoną na pasku zadań; skróty w menu Start i na pulpicie
  (`setup.bat`, `python -m fotofix.shortcuts`) — przypięta ikona i otwarte okno to jeden przycisk.
- Daty: przesunięcie, ustawienie, synchronizacja zegara aparatu względem wzorca, daty kolejno co N s, data z nazwy
  pliku — wszystkie pola dat naraz, z obsługą dat QuickTime w UTC i `Keys:CreationDate` ze strefą dla filmów.
- Lokalizacja z najbliższych w czasie zdjęć z GPS, z mapy, ze współrzędnych; uzupełnianie hurtem z sąsiadów.
- Obrót ręczny i wykrywany przez AI (tylko znacznik orientacji).
- Anomalie dat: zegar względem GPS i względem telefonów, reset zegara, rok z nazwy folderu, data w nazwie pliku,
  cofająca się data przy rosnącej numeracji, pliki odstające i bez daty.
- Podgląd „było → będzie”, zapis w tle, dziennik i cofanie zmian, naprawa pozostałości `_exiftool_tmp`.
- Log błędów w `%LOCALAPPDATA%\FotoFix\fotofix.log`.
- `tools/demo_photos.py` — sztuczny folder do testów i zrzutów ekranu.

### Zmienione
- Strefa czasowa z bazy IANA z historycznym czasem letnim (jak Immich); Windows liczył starsze daty
  według dzisiejszych reguł, co dawało godzinę różnicy.
- Wykrywanie „aparat vs telefony” ograniczone do przesunięć w skali doby — nie zgłasza już fałszywie
  zdjęć z aparatu zrobionych w inne dni niż telefonem.

### Poprawione
- Zapis do pliku otwartego w podglądzie (np. zatrzymane wideo) nie kończy się już błędem
  „Error renaming temporary file”.
- Błąd pojedynczej operacji nie wyłącza już całego programu.
