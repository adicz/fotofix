@echo off
rem Okno programu FotoFix. Folder mozna podac od razu: fotofix-gui.bat "C:\Zdjecia\24 Wakacje"
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo Najpierw uruchom setup.bat
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" "%~dp0fotofix-gui.pyw" %*
