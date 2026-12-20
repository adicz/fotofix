"""Lokalny serwer: interfejs (static/), API JSON, zapis i wykrywanie obrotu w tle, podgląd plików
(wideo z obsługą Range). Słucha tylko na 127.0.0.1 i odrzuca żądania z innych stron (Host/Origin)."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import threading
import time
import traceback
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

from .. import anomalies, changes, dates, media
from ..exiftool import NO_WINDOW, ExifTool
from ..rotate import Rotator
from ..thumbs import Thumbs

STATIC = os.path.join(os.path.dirname(__file__), "static")
APP_DIR = os.environ.get("FOTOFIX_DIR") or os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "FotoFix")
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".png": "image/png", ".svg": "image/svg+xml", ".json": "application/json",
        ".ico": "image/x-icon"}
VIDEO_MIME = {"mp4": "video/mp4", "m4v": "video/mp4", "mov": "video/quicktime", "3gp": "video/3gpp", "webm": "video/webm"}
FAST_SIZE = 2_000_000  # tyle mniej więcej zapisuje szybka zmiana nagłówka (do paska postępu)
LOCAL_RE = re.compile(r"^(127\.0\.0\.1|localhost):\d+$")
ORIGIN_RE = re.compile(r"^http://(127\.0\.0\.1|localhost):\d+$")


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def is_network_path(p: str) -> bool:
    if p.startswith("\\\\") or p.startswith("//"):
        return True
    m = re.match(r"^([a-zA-Z]):", p)
    if not m or os.name != "nt":
        return False
    import ctypes
    return ctypes.windll.kernel32.GetDriveTypeW(f"{m.group(1)}:\\") == 4  # DRIVE_REMOTE


def leftover_state(tmp: str) -> str:
    """Pozostałość zapisu exiftool (plik.ext_exiftool_tmp). Stan oryginału decyduje, co z nią zrobić:
      stale   — oryginał cały, tmp to niedokończona kopia → można usunąć
      orphan  — oryginału nie ma (exiftool go skasował, ale nie zdążył podmienić) → tmp to jedyna,
                pełna wersja pliku → przywrócić pod oryginalną nazwę
      pending — oryginał skasowany, ale wciąż otwarty przez jakiś program (Windows/SMB: „odmowa
                dostępu”); po jego zamknięciu zniknie i tmp stanie się orphan → niczego nie ruszać"""
    orig = changes.leftover_original(tmp)
    if not os.path.exists(orig):
        return "orphan"
    try:
        with open(orig, "rb"):
            return "stale"
    except OSError:
        return "pending"


class App:
    def __init__(self) -> None:
        self.exif = ExifTool()
        self.thumbs = Thumbs(os.path.join(APP_DIR, "cache", "thumbs"), self.exif)
        self.rotator = Rotator(os.path.join(APP_DIR, "models"))
        self.journal = changes.Journal(os.path.join(APP_DIR, "journal.jsonl"))
        self.folder: str | None = None
        self.recursive = True
        self.network = False
        self.items: list[dict] = []
        self.gen = 0
        self.scan = {"running": False, "done": 0, "total": 0, "error": None}
        self.rot = {"running": False, "done": 0, "total": 0, "error": None, "results": {}}
        self.job: dict | None = None
        self.window = None  # okno pywebview (dialog wyboru folderu)
        # Otwarte strumienie plików ze zdjęciami (podgląd wideo). Otwarty uchwyt blokuje podmianę
        # pliku przez exiftool („Error renaming temporary file”), więc przed zapisem je zamykamy.
        self.streams: dict[str, set] = {}
        self.streams_lock = threading.Lock()

    # --- pomocnicze ---
    def item(self, id_) -> dict | None:
        return next((i for i in self.items if i["id"] == id_), None)

    def job_running(self) -> bool:
        return bool(self.job and self.job["running"])

    def track(self, path: str, entry) -> None:
        with self.streams_lock:
            self.streams.setdefault(path, set()).add(entry)

    def untrack(self, path: str, entry) -> None:
        with self.streams_lock:
            s = self.streams.get(path)
            if s:
                s.discard(entry)
                if not s:
                    del self.streams[path]

    def release_file(self, path: str) -> None:
        """Zamyka podglądy danego pliku przed zapisem do niego."""
        with self.streams_lock:
            entries = list(self.streams.pop(path, ()))
        for f, conn in entries:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                f.close()
            except Exception:
                pass

    def refresh_items(self, lst: list[dict]) -> list[dict]:
        updated = media.read_items(self.exif, [i["path"] for i in lst], self.folder, 0)
        for old, u in zip(lst, updated):
            u["id"] = old["id"]
            try:
                self.items[self.items.index(old)] = u
            except ValueError:
                pass
            self.rot["results"].pop(u["id"], None)
        return updated

    # --- skan ---
    def open_folder(self, folder: str, recursive: bool) -> None:
        if self.job_running():
            raise ApiError("Trwa zapis — poczekaj na koniec")
        self.gen += 1
        gen = self.gen
        self.folder, self.recursive, self.items = folder, recursive, []
        self.network = is_network_path(folder)
        self.scan = {"running": True, "done": 0, "total": 0, "error": None}
        self.rot = {"running": False, "done": 0, "total": 0, "error": None, "results": {}}

        def body() -> None:
            try:
                files = media.list_files(folder, recursive)
                if gen != self.gen:
                    return
                self.scan["total"] = len(files)

                def progress(n):
                    if gen == self.gen:
                        self.scan["done"] = n

                items = media.read_items(self.exif, files, folder, 1, progress, lambda: gen != self.gen)
                if gen == self.gen:
                    self.items = items
            except Exception as exc:
                traceback.print_exc()
                if gen == self.gen:
                    self.scan["error"] = str(exc)
            finally:
                if gen == self.gen:
                    self.scan["running"] = False

        threading.Thread(target=body, daemon=True).start()

    # --- pozostałości zapisu ---
    def list_leftovers(self) -> list[dict]:
        if not self.folder:
            return []
        out = []

        def walk(d: str) -> None:
            try:
                entries = list(os.scandir(d))
            except OSError:
                return
            for e in entries:
                try:
                    if e.is_dir(follow_symlinks=False):
                        if self.recursive and not e.name.startswith("."):
                            walk(e.path)
                    elif e.name.lower().endswith("_exiftool_tmp"):
                        out.append({"rel": media.rel_path(e.path, self.folder), "state": leftover_state(e.path)})
                except OSError:
                    continue

        walk(self.folder)
        return out

    # --- zapis w tle: postęp, dziennik po każdym pliku, opcjonalnie daty pliku ---
    def set_file_dates(self, file: str, prev_mtime_ms: float) -> str | None:
        """Daty systemu plików = data z metadanych. Gdy wyszłaby identyczna jak przed zapisem, +1 s —
        Immich wykrywa zmianę pliku po dacie modyfikacji."""
        recs = self.exif.read_json([file], media.READ_TAGS)
        it = media.build_item(file, recs[0] if recs else None, self.folder or os.path.dirname(file), 0)
        if not it["main"] or it["main"]["fromFile"]:
            return "brak daty w metadanych"
        ts = it["main"]["ts"]
        if ts // 1000 == int(prev_mtime_ms // 1000):
            ts += 1000
        v = dates.exif_date_with_offset(ts)
        _, stderr = self.exif.run(["-m", f"-FileModifyDate={v}", f"-FileCreateDate={v}", file])
        return stderr.strip() if re.search("error", stderr, re.I) else None

    def start_job(self, label: str, tasks: list[dict], file_dates: bool = False, undo_of: str | None = None) -> None:
        if self.job_running():
            raise ApiError("Trwa inny zapis — poczekaj na koniec")
        if not tasks:
            raise ApiError("Brak zmian do zapisania")
        job = {"running": True, "label": label, "done": 0, "total": len(tasks), "current": None,
               "totalBytes": sum(t.get("size") or 0 for t in tasks), "doneBytes": 0,
               "startedAt": int(time.time() * 1000), "written": 0, "errors": [], "warnings": [], "items": []}
        self.job = job
        entry = {"id": _base36(int(time.time() * 1000)), "time": datetime.now(timezone.utc).isoformat()[:23] + "Z",
                 "label": label, "folder": self.folder, "files": []}
        if undo_of:
            entry["undoOf"] = undo_of

        def body() -> None:
            for t in tasks:
                job["current"] = t["name"]
                try:
                    prev_mtime = os.stat(t["path"]).st_mtime * 1000
                except OSError:
                    prev_mtime = 0
                try:
                    self.release_file(t["path"])
                    rec = {"path": t["path"], "changes": t["changes"]}
                    if t.get("fast"):
                        changes.write_fast(t["path"], t["changes"])
                        rec["fast"] = True
                    else:
                        changes.write_file(self.exif, t["path"], t["changes"])
                    entry["files"].append(rec)
                    # dziennik po każdym pliku — przerwanie w połowie nie gubi możliwości cofnięcia
                    if len(entry["files"]) == 1:
                        self.journal.add(entry)
                    else:
                        self.journal.save()
                    job["written"] += 1
                    if t.get("fast"):
                        w = changes.verify(self.exif, t["path"], t["changes"])
                        if w:
                            job["warnings"].append({"name": t["name"], "warning": w})
                    if file_dates and not changes.only_file_dates(t["changes"]):
                        try:
                            w = self.set_file_dates(t["path"], prev_mtime)
                        except Exception as exc:
                            w = str(exc)
                        if w:
                            job["warnings"].append({"name": t["name"], "warning": f"data pliku: {w}"})
                except Exception as exc:
                    msg = str(exc)
                    if re.search("renaming temporary file", msg, re.I):
                        msg += (" — plik był otwarty w innym programie. Nowa wersja jest w pliku _exiftool_tmp; "
                                "zamknij ten program i użyj „Napraw” na pasku pozostałości.")
                    job["errors"].append({"name": t["name"], "error": msg})
                job["done"] += 1
                job["doneBytes"] += t.get("size") or 0
            if undo_of:
                orig = self.journal.get(undo_of)
                if orig:
                    orig["undone"] = True
                    self.journal.save()
            job["current"] = None
            paths = {t["path"] for t in tasks}
            touched = [i for i in self.items if i["path"] in paths]
            try:
                job["items"] = self.refresh_items(touched) if touched else []
            except Exception:
                traceback.print_exc()
            job["finishedAt"] = int(time.time() * 1000)
            job["running"] = False

        threading.Thread(target=body, daemon=True).start()

    # --- wykrywanie obrotu ---
    def run_rotation(self, ids: list) -> None:
        lst = [i for i in (self.item(x) for x in ids) if i and i["kind"] == "image"]
        self.rot = {"running": True, "done": 0, "total": len(lst), "error": None, "results": self.rot["results"],
                    "downloading": None}
        rot, gen = self.rot, self.gen

        def body() -> None:
            try:
                if not self.rotator.has_model():
                    stop = threading.Event()

                    def watch():
                        while not stop.wait(0.3):
                            rot["downloading"] = self.rotator.download
                    threading.Thread(target=watch, daemon=True).start()
                    try:
                        self.rotator.load()
                    finally:
                        stop.set()
                        rot["downloading"] = None
                for it in lst:
                    if gen != self.gen:
                        return
                    try:
                        p = self.rotator.predict(self.thumbs.preview(it, 640))
                        rot["results"][it["id"]] = {"fixCW": p["fixCW"], "conf": round(p["conf"], 3)}
                    except Exception as exc:
                        rot["results"][it["id"]] = {"error": str(exc)}
                    rot["done"] += 1
            except Exception as exc:
                traceback.print_exc()
                rot["error"] = str(exc)
            finally:
                rot["running"] = False

        threading.Thread(target=body, daemon=True).start()

    # --- wybór folderu: okno pywebview, a w trybie przeglądarki — dialog Windows przez PowerShell ---
    def pick_folder(self, initial: str | None) -> str | None:
        if self.window is not None:
            import webview
            fd = getattr(webview, "FileDialog", None)
            dtype = fd.FOLDER if fd else webview.FOLDER_DIALOG
            kw = {"directory": initial} if initial and os.path.isdir(initial) else {}
            res = self.window.create_file_dialog(dtype, **kw)
            return (res[0] if isinstance(res, (list, tuple)) else res) if res else None
        init = f"$f.SelectedPath = '{initial.replace(chr(39), chr(39) * 2)}'" if initial else ""
        ps = f"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Windows.Forms
$f = New-Object System.Windows.Forms.FolderBrowserDialog
$f.Description = 'Wybierz folder ze zdjęciami'
$f.ShowNewFolderButton = $false
{init}
$owner = New-Object System.Windows.Forms.Form -Property @{{ TopMost = $true }}
if ($f.ShowDialog($owner) -eq 'OK') {{ Write-Output $f.SelectedPath }}"""
        p = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", ps], capture_output=True,
                           creationflags=NO_WINDOW)
        out = p.stdout.decode("utf-8", "replace").strip()
        return out or None

    def shutdown(self) -> None:
        self.gen += 1
        self.exif.close()


def _base36(n: int) -> str:
    chars = "0123456789abcdefghijklmnopqrstuvwxyz"
    s = ""
    while n:
        n, r = divmod(n, 36)
        s = chars[r] + s
    return s or "0"


# --- HTTP --------------------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    app: App
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # ciszej w konsoli
        pass

    def send_body(self, status: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {"Cache-Control": "no-store"}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, data, status: int = 200) -> None:
        self.send_body(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def send_text(self, status: int, text: str) -> None:
        self.send_body(status, text.encode("utf-8"), "text/plain; charset=utf-8")

    def read_body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        if n > 20_000_000:
            raise ApiError("za duże żądanie", 413)
        return json.loads(self.rfile.read(n).decode("utf-8") or "{}")

    def send_static(self, rel: str) -> None:
        base = os.path.realpath(STATIC)
        f = os.path.realpath(os.path.join(base, rel))
        if not f.startswith(base + os.sep) or not os.path.isfile(f):
            return self.send_text(404, "Not found")
        with open(f, "rb") as fh:
            body = fh.read()
        self.send_body(200, body, MIME.get(os.path.splitext(f)[1].lower(), "application/octet-stream"),
                       {"Cache-Control": "no-cache"})

    def send_media(self, path: str, ctype: str) -> None:
        app = self.app
        job = app.job
        if job and job["running"] and job.get("current") and app.folder and \
                os.path.join(app.folder, job["current"]) == path:
            return self.send_text(409, "Trwa zapis do tego pliku")
        size = os.path.getsize(path)
        start, end, status = 0, size - 1, 200
        m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        if m:
            if m.group(1):
                start = int(m.group(1))
                end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
            elif m.group(2):
                start = max(0, size - int(m.group(2)))
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            status = 206
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command == "HEAD":
            return
        f = open(path, "rb")
        entry = (f, self.connection)
        app.track(path, entry)
        try:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(1 << 20, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)
        except (OSError, ValueError):
            # przeglądarka przerwała pobieranie albo zapis zamknął plik (release_file)
            self.close_connection = True
        finally:
            app.untrack(path, entry)
            try:
                f.close()
            except Exception:
                pass

    def do_HEAD(self):
        self.route("GET")

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def route(self, method: str) -> None:
        url = urlparse(self.path)
        p = unquote(url.path)
        try:
            # ochrona przed wywołaniem z innych stron (DNS rebinding / CSRF)
            if not LOCAL_RE.match(self.headers.get("Host") or ""):
                return self.send_json({"error": "host"}, 403)
            origin = self.headers.get("Origin")
            if method == "POST" and origin and not ORIGIN_RE.match(origin):
                return self.send_json({"error": "origin"}, 403)
            m = re.match(r"^/api/(thumb|view)/(\d+)$", p)
            if m:
                it = self.app.item(int(m.group(2)))
                if not it:
                    return self.send_text(404, "brak")
                try:
                    buf = self.app.thumbs.thumb(it, 320) if m.group(1) == "thumb" else self.app.thumbs.preview(it, 1800)
                except Exception as exc:
                    return self.send_text(500, str(exc))
                return self.send_body(200, buf, "image/jpeg", {"Cache-Control": "private, max-age=31536000"})
            m = re.match(r"^/api/file/(\d+)$", p)
            if m:
                it = self.app.item(int(m.group(1)))
                if not it:
                    return self.send_text(404, "brak")
                return self.send_media(it["path"], VIDEO_MIME.get(it["ext"], "application/octet-stream"))
            if p.startswith("/api/"):
                fn = getattr(self, f"api_{method.lower()}_{p[5:].replace('/', '_')}", None)
                if fn is None:
                    raise ApiError(f"nieznany adres {p}", 404)
                body = self.read_body() if method == "POST" else {}
                return self.send_json(fn(body))
            return self.send_static("index.html" if p == "/" else p.lstrip("/"))
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            pass
        except (ApiError, changes.OpError, ValueError) as exc:
            self.send_json({"error": str(exc)}, getattr(exc, "status", 400))
        except Exception as exc:
            traceback.print_exc()
            try:
                self.send_json({"error": str(exc)}, 500)
            except OSError:
                pass

    # --- API ---
    def api_get_state(self, b):
        a = self.app
        return {"folder": a.folder, "recursive": a.recursive, "network": a.network, "scan": a.scan,
                "count": len(a.items), "hasModel": a.rotator.has_model()}

    def api_get_items(self, b):
        return {"items": self.app.items}

    def api_post_pick(self, b):
        return {"folder": self.app.pick_folder(b.get("initial") or self.app.folder)}

    def api_post_open(self, b):
        folder = str(b.get("folder") or "").strip().strip('"')
        if not folder or not os.path.isdir(folder):
            raise ApiError("Folder nie istnieje")
        self.app.open_folder(os.path.abspath(folder), b.get("recursive") is not False)
        return {"ok": True}

    def api_post_rescan(self, b):
        if not self.app.folder:
            raise ApiError("Brak folderu")
        self.app.open_folder(self.app.folder, self.app.recursive)
        return {"ok": True}

    def api_post_preview(self, b):
        built = changes.build(b.get("op") or {}, self.app.items)
        todo = [r for r in built if r["changes"] and not changes.only_file_dates(r["changes"])]
        fast = [r for r in todo if changes.can_write_fast(r["item"], r["changes"])]
        return {"files": [{"id": r["item"]["id"], "name": r["item"]["rel"], "note": r["note"], "changes": r["changes"]}
                          for r in built],
                "network": self.app.network,
                # exiftool zapisuje plik od nowa — tyle danych trzeba przepisać
                "bytes": sum(r["item"]["size"] for r in todo),
                # filmy, w których zmieniają się same daty — wystarczy nagłówek
                "fastCount": len(fast), "fastBytes": sum(r["item"]["size"] for r in fast)}

    def api_post_apply(self, b):
        a = self.app
        op = b.get("op") or {}
        tasks = []
        for r in changes.build(op, a.items):
            if not r["changes"]:
                continue
            it = r["item"]
            fast = bool(b.get("fast")) and changes.can_write_fast(it, r["changes"])
            tasks.append({"path": it["path"], "name": it["rel"], "changes": r["changes"], "fast": fast,
                          "size": min(it["size"], FAST_SIZE) if fast else it["size"]})
        a.start_job(b.get("label") or op.get("type") or "zmiana", tasks, file_dates=bool(b.get("fileDates")))
        return {"ok": True}

    def api_get_job(self, b):
        return self.app.job

    def api_get_journal(self, b):
        return {"entries": self.app.journal.list()}

    def api_get_anomalies(self, b):
        a = self.app
        if not a.folder or a.scan["running"]:
            raise ApiError("Najpierw wczytaj folder")
        return {"findings": anomalies.analyze(a.items, os.path.basename(a.folder.rstrip("\\/")) or a.folder)}

    def api_post_undo(self, b):
        a = self.app
        e = a.journal.get(b.get("id"))
        if not e or e.get("undone"):
            raise ApiError("Nie ma czego cofać")
        tasks = []
        for f in e["files"]:
            it = next((i for i in a.items if i["path"] == f["path"]), None)
            size = it["size"] if it else 0
            fast = bool(f.get("fast"))  # cofamy tak samo, jak było zapisane
            tasks.append({"path": f["path"], "name": os.path.basename(f["path"]), "fast": fast,
                          "size": min(size, FAST_SIZE) if fast else size,
                          "changes": [{"tag": c["tag"], "before": c["after"], "after": c["before"]} for c in f["changes"]]})
        a.start_job(f"Cofnięcie: {e['label']}", tasks, file_dates=bool(b.get("fileDates")), undo_of=e["id"])
        return {"ok": True}

    def api_get_leftovers(self, b):
        return {"files": self.app.list_leftovers()}

    def api_post_leftovers_fix(self, b):
        a = self.app
        if a.job_running():
            raise ApiError("Trwa zapis — poczekaj na koniec")
        removed, restored, pending, failed = [], [], [], []
        for f in a.list_leftovers():
            tmp = os.path.join(a.folder, f["rel"])
            st = leftover_state(tmp)  # jeszcze raz, tuż przed działaniem
            try:
                if st == "stale":
                    os.unlink(tmp)
                    removed.append(f["rel"])
                elif st == "orphan":
                    os.rename(tmp, changes.leftover_original(tmp))
                    restored.append(f["rel"])
                else:
                    pending.append(f["rel"])
            except OSError as exc:
                failed.append(f"{f['rel']}: {exc}")
        return {"removed": removed, "restored": restored, "pending": pending, "failed": failed}

    def api_get_cache(self, b):
        return self.app.thumbs.stats()

    def api_post_cache_clear(self, b):
        self.app.thumbs.clear()
        return {"ok": True}

    def api_post_rotate_scan(self, b):
        if self.app.rot["running"]:
            raise ApiError("Wykrywanie już trwa")
        self.app.run_rotation(b.get("ids") or [])
        return {"ok": True}

    def api_get_rotate_status(self, b):
        return self.app.rot

    def api_post_reveal(self, b):
        it = self.app.item(b.get("id"))
        if it and os.name == "nt":
            subprocess.Popen(["explorer.exe", f"/select,{it['path']}"])
        return {"ok": True}


class Server(ThreadingHTTPServer):
    # Windows: SO_REUSEADDR pozwoliłby zająć port używany już przez inny program
    allow_reuse_address = False
    daemon_threads = True


def make_server(app: App, port: int = 8765, tries: int = 10) -> ThreadingHTTPServer:
    """Stały port (8765), żeby ustawienia interfejsu w localStorage przetrwały restart; zajęty → następny."""
    handler = type("BoundHandler", (Handler,), {"app": app})
    for p in range(port, port + tries):
        try:
            httpd = Server(("127.0.0.1", p), handler)
            return httpd
        except OSError:
            continue
    raise OSError(f"Porty {port}–{port + tries - 1} są zajęte")
