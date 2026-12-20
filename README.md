<p align="center"><img src="assets/logo.svg" width="96" alt="FotoFix"></p>

<h1 align="center">FotoFix</h1>

<p align="center">Poprawianie dat, lokalizacji i obrotu zdjęć i filmów w folderze — zanim trafią do Immicha, Google Photos czy na dysk.</p>

<p align="center"><img src="docs/img/02-anomalie.png" alt="FotoFix: siatka zdjęć i wykryte anomalie dat"></p>

> *English:* FotoFix fixes photo and video metadata in a folder before you import it into Immich or another
> gallery. It shifts and sets dates (all date fields at once, QuickTime UTC handled), copies locations from
> photos taken nearby in time, detects rotation with a small AI model, and finds suspicious dates — a camera
> with a wrong clock compared to GPS time or to phone photos, a folder year that does not match, a clock reset.
> Every change is previewed first and can be undone. The UI is in Polish.

## Co robi

Zdjęcia z kilku aparatów i telefonów rzadko mają spójne daty: lustrzanka spóźnia się godzinę, stary aparat po
wymianie baterii myśli, że jest rok 2000, zgrana kaseta ma datę zgrania, a zdjęcie z komunikatora — datę
przesłania. Galeria układa je potem w złych miejscach osi czasu. FotoFix:

- **wskazuje podejrzane daty** w całym folderze — zegar aparatu przesunięty względem GPS albo względem
  telefonów (z wyliczonym przesunięciem), reset zegara, rok niezgodny z nazwą folderu, inna data w nazwie pliku,
  cofająca się data przy rosnącej numeracji, pliki odstające i bez daty,
- **przesuwa i ustawia daty** — wszystkie pola dat w pliku naraz, synchronizacja zegara aparatu względem wzorca,
  daty kolejno co N sekund (skany), data z nazwy pliku (`IMG_20230512_143000`, `VID-20230512-WA0001`…),
- **uzupełnia lokalizację jak Immich** — z najbliższych w czasie zdjęć z GPS, z mapy albo z wklejonych współrzędnych,
- **prostuje zdjęcia** — ręcznie albo z podpowiedzią modelu AI (zmienia tylko znacznik orientacji, piksele zostają),
- **pokazuje „było → będzie”** przed każdym zapisem i pozwala **cofnąć** każdą operację, także po ponownym uruchomieniu.

Kontekstem jest tylko wybrany folder: bez bazy danych i bez importu. Miniatury i dziennik zmian program trzyma
u siebie (`%LOCALAPPDATA%\FotoFix`), nigdy w folderze ze zdjęciami. Wszystko działa lokalnie, bez internetu —
poza mapą (kafelki OpenStreetMap) i jednorazowym pobraniem modelu do wykrywania obrotu.

## Instalacja (Windows)

Gotowy plik `.exe` pojawi się w zakładce **Releases**. Do tego czasu program uruchamia się ze źródeł:

1. **Python 3.13** — w PowerShell:

   ```powershell
   winget install --id Python.Python.3.13 -e
   ```

   albo instalator z [python.org](https://www.python.org/) (zaznacz „Add python.exe to PATH”).
2. **exiftool** i **ffmpeg** w `PATH` — np.:

   ```powershell
   winget install --id OliverBetz.ExifTool -e
   ```

   ```powershell
   winget install --id Gyan.FFmpeg -e
   ```

   Sprawdź w nowym oknie PowerShell: `exiftool -ver` i `ffmpeg -version`.
3. Pobierz repozytorium (przycisk **Code → Download ZIP** albo `git clone`) i uruchom **`setup.bat`**.
   Tworzy środowisko `.venv`, instaluje biblioteki (`pillow`, `numpy`, `onnxruntime`, `pywebview`, `tzdata`,
   `tzlocal`) i dodaje skrót **FotoFix** do menu Start i na pulpit.
4. Uruchom **FotoFix** z menu Start (albo `fotofix-gui.bat`). Skrót można przypiąć do paska zadań — przypięta
   ikona i otwarte okno to jeden przycisk.

Okno programu korzysta z WebView2 (wbudowany w Windows 10/11). Na Linuksie i macOS działa wersja w przeglądarce:
`python -m fotofix --browser`.

## Jak się pracuje

### Wczytanie folderu

<img src="docs/img/01-przeglad.png" alt="Siatka zdjęć i szczegóły zaznaczonego pliku">

Wybierz folder (**Wybierz…** albo wklej ścieżkę) i kliknij **Wczytaj** — z podfolderami albo bez. Siatka grupuje
pliki według dni; znaczki na miniaturach mówią, czego brakuje (`bez GPS`, `⚠ data`, sugerowany obrót).
Zakładka **Szczegóły** pokazuje datę główną (tę, którą weźmie Immich) i wszystkie daty zapisane w pliku.

- Klik — zaznacz, Ctrl+klik — dodaj, Shift+klik — zakres, Ctrl+A — wszystkie widoczne, Esc — odznacz.
- Dwuklik albo Enter — podgląd w pełnym rozmiarze (←/→ — poprzedni/następny), filmy z odtwarzaczem.
- Filtry: bez lokalizacji, bez daty, sugerowany obrót, anomalie dat, tylko zdjęcia albo filmy.

### Anomalie dat

Zakładka **Anomalie → Szukaj anomalii** przegląda cały folder i grupuje podejrzane pliki, od najpewniejszych
(zrzut na górze strony). Niczego nie zmienia. Każdy plik trafia do jednej, najbardziej konkretnej grupy.

| Wykrywa | Jak |
|---|---|
| zegar aparatu przesunięty względem GPS | czas z satelitów (`GPSDateTime`, UTC) a data zdjęcia; pełne godziny bez zapisanej strefy to raczej wyjazd za granicę — tylko informacja |
| aparat przesunięty względem telefonów | telefon bierze czas z sieci; szukane jest przesunięcie (do ok. doby), przy którym zdjęcia z aparatu wypadają tuż obok telefonowych |
| reset zegara, przyszłość | 1 stycznia tuż po północy, data późniejsza niż dziś, aparat cyfrowy sprzed 1995 r. |
| inna data w nazwie pliku | `IMG-20240811-WA0007.jpg` z datą przesłania w metadanych |
| cofająca się data | numeracja rośnie (`DSC_0101`, `DSC_0102`…), a data się cofa — zegar przestawiany w trakcie |
| rok niezgodny z folderem | folder `'97 Kaseta VHS` albo `2024-07 Wakacje`, a pliki z innego roku |
| pliki odstające, bez daty | daleko od reszty folderu; brak daty w metadanych |

**Zaznacz** wybiera pliki grupy w siatce, a **Przesuń o…** dodatkowo wpisuje wyliczoną poprawkę w zakładce Data.

### Daty

<img src="docs/img/03-podglad.png" alt="Podgląd zmian przed zapisem">

Zakładka **Data** działa na zaznaczonych plikach:

- **Przesuń** o dni, godziny, minuty, sekundy,
- **Ustaw** konkretną datę — wszystkim tę samą, kolejno co N sekund (skany) albo jako **synchronizację zegara
  aparatu**: aktywny plik dostaje podaną datę, pozostałe przesuwają się o tę samą różnicę,
- **Data z GPS** — czas z satelitów jest dokładny także wtedy, gdy zegar aparatu był źle ustawiony. Działa dla zdjęć
  z GPS, filmów GoPro (początek nagrania) i plików RAW/GPR, które mają obok zdjęcie o tej samej nazwie. Gdy kamera nie
  miała ustalonej pozycji, podgląd ostrzega, że godzina jest mniej pewna. Godzina wychodzi w strefie komputera.
- **Data z nazwy pliku** — gdy nazwa ma tylko dzień, godzina zostaje.
- **Kopiuj / wklej datę** — prawy klik na miniaturze → *Kopiuj datę* (Ctrl+C), zaznacz pliki docelowe
  i prawy klik → *Wklej datę* (Ctrl+V). Kilka wklejanych plików dostaje kolejne sekundy, więc zachowują
  swoją kolejność (np. klipy z kasety). Tak samo działa *Kopiuj / Wklej lokalizację*.

Przesuwane są wszystkie pola dat naraz (EXIF, XMP, QuickTime, `Keys:CreationDate`), więc zostają spójne.
Daty QuickTime w filmach są w UTC i przeliczane automatycznie; filmom bez strefy FotoFix dopisuje
`Keys:CreationDate` ze strefą (jak iPhone), żeby Immich nie pokazywał ich godzinę czy dwie wcześniej.

W filmach MP4/MOV sposób zapisu samych dat wybierasz w podglądzie:

- **szybko** — zmienia się tylko nagłówek (do kilku MB), więc film 4 GB trwa ułamek sekundy, także na dysku sieciowym.
  Obraz i dźwięk zostają nietknięte. Dopisanie strefy powiększa plik o rozmiar nagłówka (zwykle do 1 MB),
- **przepisz cały plik** — exiftool tworzy nowy plik i dopiero gotowym zastępuje stary.

Każdy zapis zaczyna się od podglądu **było → będzie** z szacowanym czasem. Opcja **„ustaw też datę pliku”**
ustawia datę modyfikacji i utworzenia (widoczną w Eksploratorze) na datę z metadanych.

### Lokalizacja

<img src="docs/img/04-miejsce.png" alt="Lokalizacja z najbliższych w czasie zdjęć z GPS">

Przy pliku bez GPS zakładka **Miejsce** pokazuje najbliższe w czasie zdjęcia z lokalizacją („+24 min”)
i przycisk **Użyj** — tak jak Immich podpowiada miejsce. Można też kliknąć mapę, wkleić współrzędne
(np. z Google Maps) albo **uzupełnić hurtem** wszystkie zaznaczone pliki z sąsiadów, z limitem odstępu w czasie
i opcjonalnym uśrednianiem między sąsiadem przed i po.

### Obrót

<img src="docs/img/05-obrot.png" alt="Wykrywanie obrotu przez AI">

Obrót ręczny (90° w lewo, w prawo, 180°) albo **wykrywanie przez AI** — model sprawdza treść zdjęcia i podpowiada
obrót z pewnością; próg ustawiasz suwakiem. Zmienia się tylko znacznik orientacji (EXIF `Orientation`, w filmach
`Rotation`), bez ponownej kompresji. Model ([EfficientNetV2-S, MIT](https://huggingface.co/DuarteBarbosa/deep-image-orientation-detection),
ok. 80 MB) pobiera się przy pierwszym użyciu.

### Historia

Każdy zapis trafia do dziennika — zakładka **Historia** pozwala cofnąć dowolną operację, także z poprzednich
uruchomień. Dziennik zapisuje się po każdym pliku, więc przerwany zapis też da się cofnąć.

## Praca z Immichem

1. Skopiuj folder z dysku sieciowego **na dysk lokalny**. Zapis bezpośrednio na dysku sieciowym też działa
   (FotoFix ostrzega pasekiem u góry), ale exiftool przepisuje cały plik przez sieć, a słabe serwery NAS źle to znoszą.
2. Popraw w FotoFix.
3. Skopiuj pliki z powrotem w to samo miejsce, **bez zmiany nazw** (Immich straciłby albumy i twarze).
4. Immich → Administracja → Biblioteki zewnętrzne → **Skanuj**. Zapis zmienia datę modyfikacji pliku,
   więc skan wczyta nowe metadane.

## Formaty

| Pliki | Zapis |
|---|---|
| JPG, PNG, TIFF, WebP, HEIC, AVIF, RAW (DNG, GPR, CR2, CR3, NEF, ARW, ORF, RW2, RAF) | daty, GPS; obrót bez HEIC, AVIF, CR3 |
| MP4, MOV, M4V, 3GP | daty (QuickTime, Track, Keys), GPS (`Keys:GPSCoordinates`), obrót (`Rotation`) |
| AVI, MKV, MTS, WMV, MPG, GIF, BMP | tylko **data pliku** (modyfikacji i utworzenia) — exiftool nie zapisuje w nich metadanych |

Takie pliki mają na miniaturze znacznik **tylko odczyt**. Zmiana daty ustawia w nich datę pliku — Immich bierze ją,
gdy w pliku nie ma daty nagrania (np. `MOV*.MPG` ze starych aparatów Sony). Po skopiowaniu na NAS data modyfikacji
zostaje. Jeśli plik ma datę w metadanych (np. część MTS), ta ma pierwszeństwo i FotoFix jej nie zmieni.

## Bezpieczeństwo plików

- Zapis metadanych jest **bezstratny** — obraz i dźwięk nie są ponownie kompresowane (sprawdzone sumami SHA-256
  strumieni przed i po zapisie); plik rośnie o kilkaset bajtów.
- Szybki zapis dat w filmach dopisuje nowy nagłówek na końcu pliku i dopiero gotowy włącza, więc przerwanie w dowolnej
  chwili zostawia działający film. Po zapisie FotoFix sprawdza daty exiftoolem.
- exiftool zapisuje nową wersję obok (`plik_exiftool_tmp`) i dopiero potem podmienia oryginał. Przerwany zapis
  zostawia oryginał nietknięty. Pozostałości FotoFix wykrywa przy wczytaniu folderu, a **Napraw** rozpoznaje,
  czy kopię usunąć, czy (gdy oryginału już nie ma) przywrócić pod właściwą nazwę. Takich plików nie usuwaj ręcznie.
- Przed zapisem FotoFix zamyka własny podgląd danego pliku — otwarty plik blokowałby podmianę.
- Serwer interfejsu słucha tylko na `127.0.0.1` i odrzuca żądania z innych stron.

## Uruchamianie i ustawienia

```powershell
.venv\Scripts\python -m fotofix "C:\Zdjęcia\'24 Wakacje"
.venv\Scripts\python -m fotofix --browser
.venv\Scripts\python -m fotofix.shortcuts --remove
```

- Folder można podać od razu (też `fotofix-gui.bat "C:\Zdjęcia\'24 Wakacje"`).
- `--browser` — interfejs w przeglądarce zamiast okna, komunikaty w konsoli.
- `fotofix.shortcuts` — skróty w menu Start i na pulpicie (`--no-desktop`, `--remove`).
- Okno nie ma konsoli — komunikaty i błędy trafiają do `%LOCALAPPDATA%\FotoFix\fotofix.log`.
- Zmienne środowiskowe (opcjonalnie): `PORT` (8765), `EXIFTOOL_PATH`, `FFMPEG_PATH`, `FOTOFIX_DIR` (inny katalog
  danych), `CACHE_DAYS` (30), `CACHE_MB` (1024) — miniatury nieużywane dłużej albo ponad limit są usuwane przy starcie.

## Jak to działa

- **Data główna** — ta sama kolejność co w Immichu: `DateTimeOriginal`, `Keys:CreationDate`, `CreateDate`,
  daty QuickTime, na końcu data pliku. Plik z samą datą pliku jest traktowany jak plik bez daty.
- **Strefa czasowa** komputera jest liczona z bazy IANA (`tzdata`), jak w Immichu, z historycznymi regułami czasu
  letniego — np. w Polsce do 1995 r. kończył się we wrześniu. Sam Windows stosuje dzisiejsze reguły do wszystkich lat,
  co dla starszych zdjęć dawałoby godzinę różnicy.
- **Przesunięcie** zmienia czas ścienny w polach lokalnych i czas bezwzględny w polach UTC, więc zmiana czasu
  letniego między starą a nową datą nie przesuwa godziny.
- **Zapis** — jeden proces exiftool (`-stay_open`), zapis w tle z postępem.

| Plik | Zawartość |
|---|---|
| `fotofix/dates.py` | daty: odczyt, data główna, przesuwanie, data z nazwy, strefy |
| `fotofix/media.py` | skan folderu, model pliku z rekordów exiftool |
| `fotofix/changes.py` | operacje → zmiany „było → będzie”, zapis, dziennik do cofania |
| `fotofix/mp4.py` | szybka zmiana dat w nagłówku MP4/MOV, czas GPS z GoPro |
| `fotofix/anomalies.py` | wykrywanie podejrzanych dat |
| `fotofix/thumbs.py`, `rotate.py` | miniatury (Pillow, ffmpeg, podglądy RAW), obrót AI (ONNX) |
| `fotofix/gui/` | serwer HTTP, okno pywebview, interfejs `static/` |
| `fotofix/shortcuts.py` | skróty w menu Start i na pulpicie |

## Folder testowy

`tools/demo_photos.py` tworzy sztuczny folder: rysowane krajobrazy z metadanymi telefonu z GPS, lustrzanki ze
spóźnionym zegarem, aparatu z GPS i przestawionym zegarem, zdjęcie z komunikatora, skan bez daty, przekręcone zdjęcie,
reset zegara i zgraną kasetę z rokiem zgrania. Wszystkie zrzuty ekranu w tym pliku powstały na takim folderze.

```powershell
.venv\Scripts\python tools\demo_photos.py demo
```

Testy jednostkowe uruchamia `.venv\Scripts\python -m unittest discover tests`.

## Licencja

[GPL-3.0](LICENSE). Program wywołuje [ExifTool](https://exiftool.org/) i [ffmpeg](https://ffmpeg.org/), które mają
własne licencje. W repozytorium jest [Leaflet](https://leafletjs.com/) 1.9.4 (BSD-2-Clause). Model do wykrywania
obrotu (MIT) i kafelki mapy (© współtwórcy [OpenStreetMap](https://www.openstreetmap.org/copyright)) są pobierane
z internetu. Zmiany w kolejnych wersjach opisuje [CHANGELOG.md](CHANGELOG.md).
