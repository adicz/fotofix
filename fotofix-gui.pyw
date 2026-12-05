"""Uruchamia okno FotoFix (dwuklik w Windows; .pyw = bez okna konsoli)."""
import os
import sys
import time
from pathlib import Path

# pythonw nie ma konsoli — komunikaty i błędy idą do %LOCALAPPDATA%\FotoFix\fotofix.log
if sys.stderr is None or sys.stdout is None:
    log_dir = Path(os.environ.get("FOTOFIX_DIR") or Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "FotoFix")
    log_dir.mkdir(parents=True, exist_ok=True)
    log = log_dir / "fotofix.log"
    if log.exists() and log.stat().st_size > 2_000_000:
        log.replace(log.with_suffix(".log.old"))
    sys.stdout = sys.stderr = open(log, "a", encoding="utf-8", buffering=1)
    print(f"--- start {time.strftime('%Y-%m-%d %H:%M:%S')}")

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fotofix.__main__ import main  # noqa: E402

sys.exit(main())
