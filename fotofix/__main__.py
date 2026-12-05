"""python -m fotofix [folder] [--browser] [--no-open] [--port=8765]"""

from __future__ import annotations

import argparse
import sys

from . import __version__


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="fotofix", description="Poprawianie metadanych zdjęć i filmów w folderze.")
    ap.add_argument("folder", nargs="?", help="folder do wczytania od razu")
    ap.add_argument("--browser", action="store_true", help="interfejs w przeglądarce zamiast w oknie programu")
    ap.add_argument("--no-open", action="store_true", help="tylko serwer, bez otwierania interfejsu")
    ap.add_argument("--port", type=int, default=0, help="port (domyślnie 8765, zajęty → następny)")
    ap.add_argument("--version", action="version", version=f"FotoFix {__version__}")
    args = ap.parse_args(argv)
    from .gui import run
    return run(args.folder, browser=args.browser, port=args.port, open_ui=not args.no_open)


if __name__ == "__main__":
    sys.exit(main())
