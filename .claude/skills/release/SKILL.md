---
name: release
description: Wydanie nowej wersji FotoFix — podbicie numeru, nota zmian w CHANGELOG.md, commit i tag vX.Y.Z (push po potwierdzeniu). Użyj, gdy użytkownik prosi o wydanie, release, nową wersję, tag albo notę zmian.
---

# Wydanie FotoFix

Wydanie = tag `vX.Y.Z` na `main`. Po wypchnięciu tagu GitHub Actions (`.github/workflows/release.yml`, workflow
`wydanie`) uruchamia testy i tworzy wydanie, a jego opis bierze z sekcji `## [X.Y.Z]` w `CHANGELOG.md`. Dlatego ta
sekcja musi istnieć w commicie z tagiem.

## Kroki

1. **Stan repo.** Uruchom `git status --short` i `git branch --show-current`.
   - Gałąź musi być `main`, a drzewo czyste.
   - Niezatwierdzone zmiany: pokaż je i zapytaj, czy wejść z nimi do wydania (osobny commit przed wydaniem), czy przerwać.
2. **Co się zmieniło.** Ostatni tag: `git describe --tags --abbrev=0`. Gdy tagu nie ma, weź całą historię.
   Następnie:
   - `git log <tag>..HEAD --pretty=format:"%h %s%n%b"`,
   - `git diff --stat <tag>..HEAD`.

   Przy niejasnych commitach zajrzyj w diff.
3. **Numer wersji** (SemVer, aktualny w `fotofix/__init__.py`):
   - nowe funkcje → minor (2.0.0 → 2.1.0),
   - same poprawki → patch (2.0.0 → 2.0.1),
   - niezgodne zmiany (format dziennika `journal.jsonl`, wymagania, CLI) → major.

   Zaproponuj numer **i treść noty**, potem poczekaj na akceptację użytkownika.
4. **Nota zmian** w `CHANGELOG.md`: nowa sekcja nad poprzednią, w formacie `## [X.Y.Z] - RRRR-MM-DD`.
   Podsekcje: `### Dodane`, `### Zmienione`, `### Poprawione`, `### Usunięte` (tylko niepuste).
   - Pisz po polsku, z perspektywy użytkownika programu („Przesunięcie zachowuje…”), nie commitów.
   - Jedna myśl na punkt, bez hashy commitów.
   - Zero danych prywatnych: imion, ścieżek z dysków, nazw folderów i urządzeń użytkownika.
   - Jeśli istnieje sekcja `## [Nieopublikowane]`, przenieś jej punkty do nowej wersji.
5. **Numer w kodzie:** `__version__ = "X.Y.Z"` w `fotofix/__init__.py`.
6. **Testy:** `.venv\Scripts\python -m unittest discover tests`. Gdy któryś nie przechodzi, przerwij i pokaż wynik.
7. **Zrzuty ekranu** (gdy zmienił się wygląd): odśwież `docs/img/` na folderze z `tools/demo_photos.py` —
   nigdy na prawdziwych zdjęciach; w polu ścieżki neutralna ścieżka, np. `C:\Zdjęcia\Demo`.
8. **Commit i tag:**

   ```powershell
   git add CHANGELOG.md fotofix/__init__.py
   git commit -m "Wydanie vX.Y.Z"
   git tag -a vX.Y.Z -m "FotoFix X.Y.Z"
   ```

   W commitach i tagach **nie dodawaj** stopki `Co-Authored-By`, „Generated with Claude Code” ani linku do sesji.
   Autor bez adresu e-mail (`git config user.email ""` w tym repo), jak w pierwszym wydaniu.
9. **Push — dopiero po wyraźnym „tak”.** Pokaż obie komendy i zapytaj:

   ```powershell
   git push origin main
   ```

   ```powershell
   git push origin vX.Y.Z
   ```

   Po wypchnięciu podaj link do zakładki Actions lub Releases. Jeśli workflow `wydanie` się nie powiedzie,
   najczęstsze przyczyny to:
   - brak sekcji wersji w `CHANGELOG.md`,
   - nieprzechodzące testy,
   - wydanie o tej nazwie już istnieje.

## Poprawka nieudanego wydania

Gdy tag nie został wypchnięty, usuń go lokalnie (`git tag -d vX.Y.Z`), popraw i powtórz od kroku 8.

Gdy tag został wypchnięty, nie przesuwaj go. Wydaj kolejną wersję patch.

## Później: plik exe

Budowanie `.exe` (PyInstaller) nie jest jeszcze częścią wydania. Gdy powstanie, dojdzie tu krok lokalnego builda
(`build.bat`), a w `release.yml` job na runnerze `windows-latest` dołączający paczkę do wydania.
