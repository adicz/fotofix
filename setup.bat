@echo off
rem Tworzy srodowisko .venv, instaluje biblioteki i dodaje skrot FotoFix (menu Start, pulpit).
rem Jednorazowo, potrzebny internet.
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 -m venv .venv
) else (
  python -m venv .venv
)
if not exist ".venv\Scripts\python.exe" (
  echo Nie udalo sie utworzyc .venv - czy Python jest zainstalowany? Zobacz README.md
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo Instalacja bibliotek nie powiodla sie.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m fotofix.shortcuts
where exiftool >nul 2>nul
if errorlevel 1 echo UWAGA: brak exiftool w PATH - zobacz README.md
where ffmpeg >nul 2>nul
if errorlevel 1 echo UWAGA: brak ffmpeg w PATH - zobacz README.md
echo.
echo Gotowe. Uruchom FotoFix z menu Start albo fotofix-gui.bat
pause
