"""Skróty FotoFix w menu Start i na pulpicie (Windows): ikona programu i AppUserModelID równy oknu,
dzięki czemu przypięta ikona i otwarte okno to jeden przycisk na pasku zadań.

    python -m fotofix.shortcuts            # menu Start + pulpit
    python -m fotofix.shortcuts --no-desktop
    python -m fotofix.shortcuts --remove
"""

from __future__ import annotations

import argparse
import base64
import os
import subprocess
import sys
from pathlib import Path

from .exiftool import NO_WINDOW
from .gui import APP_ID

ROOT = Path(__file__).resolve().parent.parent
ICON = ROOT / "assets" / "fotofix.ico"
NAME = "FotoFix.lnk"

# IShellLink + IPropertyStore (System.AppUserModel.ID) — WScript.Shell nie ustawia AppUserModelID
CSHARP = r"""
using System;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Text;

namespace FotoFixLnk {
  [ComImport, Guid("000214F9-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IShellLinkW {
    void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder f, int cch, IntPtr fd, uint flags);
    void GetIDList(out IntPtr pidl);
    void SetIDList(IntPtr pidl);
    void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int cch);
    void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string s);
    void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int cch);
    void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string s);
    void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int cch);
    void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string s);
    void GetHotkey(out short k);
    void SetHotkey(short k);
    void GetShowCmd(out int c);
    void SetShowCmd(int c);
    void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int cch, out int i);
    void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string s, int i);
    void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string s, uint r);
    void Resolve(IntPtr hwnd, uint flags);
    void SetPath([MarshalAs(UnmanagedType.LPWStr)] string s);
  }

  [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IPropertyStore {
    void GetCount(out uint n);
    void GetAt(uint i, out PropertyKey k);
    void GetValue(ref PropertyKey k, IntPtr pv);
    void SetValue(ref PropertyKey k, IntPtr pv);
    void Commit();
  }

  [StructLayout(LayoutKind.Sequential, Pack = 4)]
  struct PropertyKey { public Guid fmtid; public uint pid; }

  [ComImport, Guid("00021401-0000-0000-C000-000000000046")]
  class CShellLink { }

  public static class Lnk {
    public static void Create(string lnk, string target, string args, string dir, string icon, string desc, string appId) {
      var link = (IShellLinkW)new CShellLink();
      link.SetPath(target);
      link.SetArguments(args);
      link.SetWorkingDirectory(dir);
      link.SetIconLocation(icon, 0);
      link.SetDescription(desc);
      // PROPVARIANT (24 B na x64): VT_LPWSTR = 31, wskaźnik na tekst od bajtu 8
      IntPtr pv = Marshal.AllocCoTaskMem(24);
      for (int i = 0; i < 24; i++) Marshal.WriteByte(pv, i, 0);
      Marshal.WriteInt16(pv, 0, 31);
      IntPtr str = Marshal.StringToCoTaskMemUni(appId);
      Marshal.WriteIntPtr(pv, 8, str);
      var key = new PropertyKey { fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), pid = 5 };
      var store = (IPropertyStore)link;
      store.SetValue(ref key, pv);
      store.Commit();
      Marshal.FreeCoTaskMem(str);
      Marshal.FreeCoTaskMem(pv);
      ((IPersistFile)link).Save(lnk, true);
    }
  }
}
"""


def _ps_str(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def locations(desktop: bool = True) -> list[Path]:
    appdata = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    out = [appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / NAME]
    if desktop:
        # pulpit może być przeniesiony (OneDrive) — pytamy system
        p = subprocess.run(["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"],
                           capture_output=True, text=True, creationflags=NO_WINDOW)
        d = p.stdout.strip()
        out.append(Path(d) / NAME if d else Path.home() / "Desktop" / NAME)
    return out


def create(desktop: bool = True, targets: list[Path] | None = None) -> list[Path]:
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe") if exe.name.lower() == "python.exe" else exe
    if not pythonw.is_file():
        raise FileNotFoundError(f"Brak {pythonw} — uruchom setup.bat")
    targets = targets or locations(desktop)
    calls = "\n".join(
        f"[FotoFixLnk.Lnk]::Create({_ps_str(str(t))}, {_ps_str(str(pythonw))}, "
        f"{_ps_str(chr(34) + str(ROOT / 'fotofix-gui.pyw') + chr(34))}, {_ps_str(str(ROOT))}, {_ps_str(str(ICON))}, "
        f"'FotoFix — daty, lokalizacja i obrót zdjęć przed Immichem', {_ps_str(APP_ID)})" for t in targets)
    script = f"$ErrorActionPreference = 'Stop'\nAdd-Type -TypeDefinition @'\n{CSHARP}\n'@\n{calls}\n"
    # -EncodedCommand: przez stdin PowerShell czyta linia po linii i psuje wielowierszowy here-string
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout).strip() or f"powershell kod {p.returncode}")
    return [t for t in targets if t.exists()]


def remove() -> list[Path]:
    gone = []
    for t in locations(True):
        if t.exists():
            t.unlink()
            gone.append(t)
    return gone


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m fotofix.shortcuts", description="Skróty FotoFix (menu Start, pulpit).")
    ap.add_argument("--no-desktop", action="store_true", help="tylko menu Start")
    ap.add_argument("--remove", action="store_true", help="usuń skróty")
    args = ap.parse_args(argv)
    if sys.platform != "win32":
        print("Skróty są tylko dla Windows.")
        return 0
    if args.remove:
        for t in remove():
            print(f"Usunięto: {t}")
        return 0
    for t in create(desktop=not args.no_desktop):
        print(f"Skrót: {t}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
