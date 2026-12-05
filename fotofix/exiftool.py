"""Jeden długo żyjący proces exiftool (-stay_open). Polecenia idą po kolei (blokada), bo exiftool
obsługuje jedno naraz. Koniec odpowiedzi rozpoznajemy po znacznikach na stdout (-execute) i stderr (-echo4)."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import threading

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class ExifToolError(Exception):
    pass


class ExifTool:
    def __init__(self, binary: str | None = None):
        self.bin = binary or os.environ.get("EXIFTOOL_PATH") or "exiftool"
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()
        self.seq = 0
        self.err_lines: queue.Queue[str | None] = queue.Queue()

    def _start(self) -> None:
        if self.proc and self.proc.poll() is None:
            return
        try:
            self.proc = subprocess.Popen([self.bin, "-stay_open", "True", "-@", "-"], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
        except OSError as exc:
            raise ExifToolError(f"Nie można uruchomić exiftool ({self.bin}): {exc}") from exc
        self.err_lines = queue.Queue()
        threading.Thread(target=self._read_err, args=(self.proc, self.err_lines), daemon=True).start()

    @staticmethod
    def _read_err(proc: subprocess.Popen, q: queue.Queue) -> None:
        for raw in proc.stderr:
            q.put(raw.decode("utf-8", "replace").rstrip("\r\n"))
        q.put(None)

    def run(self, args: list[str]) -> tuple[str, str]:
        """Wykonuje polecenie; zwraca (stdout, stderr)."""
        with self.lock:
            self._start()
            self.seq += 1
            n = self.seq
            lines = ["-charset", "filename=utf8", *args, "-echo4", f"{{done{n}}}", f"-execute{n}"]
            # argumenty po jednym w linii; znaki nowej linii w wartościach niedozwolone
            data = "\n".join(str(a).replace("\r", " ").replace("\n", " ") for a in lines) + "\n"
            try:
                self.proc.stdin.write(data.encode("utf-8"))
                self.proc.stdin.flush()
            except OSError as exc:
                self.proc = None
                raise ExifToolError(f"exiftool zakończył działanie: {exc}") from exc
            out = []
            marker = f"{{ready{n}}}".encode()
            while True:
                raw = self.proc.stdout.readline()
                if not raw:
                    self.proc = None
                    raise ExifToolError("exiftool zakończył działanie")
                if raw.rstrip(b"\r\n") == marker:
                    break
                out.append(raw)
            err = []
            done = f"{{done{n}}}"
            while True:
                try:
                    line = self.err_lines.get(timeout=30)
                except queue.Empty:
                    break
                if line is None or line == done:
                    break
                err.append(line)
            return b"".join(out).decode("utf-8", "replace"), "\n".join(err)

    def read_json(self, files: list[str], tags: list[str]) -> list[dict]:
        if not files:
            return []
        stdout, stderr = self.run(["-json", "-G1", "-a", "-n", *tags, *files])
        if not stdout.strip():
            if stderr.strip():
                print("exiftool:", stderr.strip())
            return []
        return json.loads(stdout)

    def close(self) -> None:
        with self.lock:
            if self.proc and self.proc.poll() is None:
                try:
                    self.proc.stdin.write(b"-stay_open\nFalse\n")
                    self.proc.stdin.flush()
                    self.proc.wait(timeout=5)
                except (OSError, subprocess.TimeoutExpired):
                    self.proc.kill()
            self.proc = None
