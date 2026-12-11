"""Windows bits shared by Dock and its installer: shortcuts, the Desktop / Start menu folders, the entry in
«Установленные приложения», and deleting a folder after the program that lives in it has exited.
Standard library only, so the small installer can use it too.

Made by The_Histi
"""
import ctypes
import os
import re
import subprocess
import uuid
import winreg
from ctypes import wintypes

NO_WINDOW = 0x08000000
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Dock"
FOLDERS = {"desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",      # follows OneDrive-moved desktops
           "programs": "{A77F5D77-2E2B-44C3-A6A2-ABA601054A51}"}     # Start menu → Programs, this user
override = {}                                                        # tests point these at temp folders


class ShellError(Exception):
    pass


def folder(kind):
    if kind in override:
        return override[kind]

    class GUID(ctypes.Structure):
        _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]
    u = uuid.UUID(FOLDERS[kind])
    g = GUID(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:]))
    p = ctypes.c_wchar_p()
    if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(p)) != 0:
        raise ShellError("Windows не сказал, где " + ("рабочий стол" if kind == "desktop" else "меню «Пуск»"))
    try:
        return p.value
    finally:
        ctypes.windll.ole32.CoTaskMemFree(p)


def safe_name(name, fallback="app"):
    n = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", str(name)).strip(" .")[:40]
    return n or fallback


# --------------------------------------------------------------------------- .lnk through Windows' own IShellLink
# (no PowerShell: a hidden script launched by an unsigned exe looks like malware to antivirus software)
def _guid(text):
    class GUID(ctypes.Structure):
        _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]
    u = uuid.UUID(text)
    return GUID(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:]))


CLSID_SHELLLINK = "{00021401-0000-0000-C000-000000000046}"
IID_ISHELLLINKW = "{000214F9-0000-0000-C000-000000000046}"
IID_IPERSISTFILE = "{0000010b-0000-0000-C000-000000000046}"
HRESULT = ctypes.c_long


def _call(obj, index, *args, types=()):
    """Call method #index of a COM object's vtable."""
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    fn = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, *types)(vtbl[index])
    hr = fn(obj, *args)
    if hr < 0:
        raise ShellError(f"Windows вернул ошибку 0x{hr & 0xFFFFFFFF:08X}")
    return hr


class _Com:
    """CoInitialize for this thread (Dock calls it from worker threads too) and an IShellLinkW."""
    def __enter__(self):
        ole = ctypes.windll.ole32
        self.inited = ole.CoInitializeEx(None, 2) in (0, 1)          # STA; already set up is fine
        self.link = ctypes.c_void_p()
        hr = ole.CoCreateInstance(ctypes.byref(_guid(CLSID_SHELLLINK)), None, 1,
                                  ctypes.byref(_guid(IID_ISHELLLINKW)), ctypes.byref(self.link))
        if hr < 0:
            self.__exit__(); raise ShellError(f"ярлыки недоступны (0x{hr & 0xFFFFFFFF:08X})")
        self.file = ctypes.c_void_p()
        _call(self.link, 0, ctypes.byref(_guid(IID_IPERSISTFILE)), ctypes.byref(self.file),
              types=(ctypes.c_void_p, ctypes.c_void_p))
        return self

    def __exit__(self, *a):
        for obj in (getattr(self, "file", None), getattr(self, "link", None)):
            if obj:
                vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
                ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])(obj)     # Release
        if self.inited:
            ctypes.windll.ole32.CoUninitialize()


W = (ctypes.c_wchar_p,)


def make_shortcuts(links):
    """links: [{lnk, target, args?, icon?, desc?}] → the .lnk paths written (atomically: .tmp then rename)."""
    made = []
    for l in links:
        os.makedirs(os.path.dirname(l["lnk"]), exist_ok=True)
        tmp = l["lnk"] + ".tmp"
        try:
            with _Com() as c:
                _call(c.link, 20, l["target"], types=W)                                   # SetPath
                _call(c.link, 9, os.path.dirname(l["target"]), types=W)                  # SetWorkingDirectory
                _call(c.link, 11, l.get("args", ""), types=W)                           # SetArguments
                _call(c.link, 7, l.get("desc", "")[:250], types=W)                      # SetDescription
                _call(c.link, 17, l.get("icon") or l["target"], 0, types=(ctypes.c_wchar_p, ctypes.c_int))
                _call(c.file, 6, tmp, True, types=(ctypes.c_wchar_p, wintypes.BOOL))     # IPersistFile::Save
            os.replace(tmp, l["lnk"])
        except OSError as e:
            raise ShellError(f"ярлык не создался ({e.__class__.__name__})")
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        made.append(l["lnk"])
    return made


def read_shortcut(lnk):
    """Target of a .lnk (for tests and for checking our own shortcuts)."""
    with _Com() as c:
        _call(c.file, 5, lnk, 0, types=(ctypes.c_wchar_p, wintypes.DWORD))              # IPersistFile::Load
        buf = ctypes.create_unicode_buffer(1024)
        _call(c.link, 3, buf, 1024, None, 0,                                             # GetPath
              types=(ctypes.c_wchar_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD))
        return buf.value


def _roots():
    """Folders our shortcuts may live in: today's Desktop / Start menu, plus the usual Desktop places in the
    profile (after OneDrive moves the Desktop, the old shortcuts stay in the old one)."""
    out = []
    for kind in FOLDERS:
        try:
            out.append(folder(kind))
        except ShellError:
            pass
    if "desktop" not in override:
        home = os.environ.get("USERPROFILE", "")
        out.append(os.path.join(home, "Desktop"))
        try:
            out += [os.path.join(home, d, "Desktop") for d in os.listdir(home) if d.lower().startswith("onedrive")]
        except OSError:
            pass
    return [os.path.normcase(os.path.realpath(r)) for r in out if r]


def remove_shortcuts(paths):
    """Only .lnk files on a Desktop or in the Start menu: a bad record can never delete anything else."""
    roots = _roots()
    for p in paths or []:
        rp = os.path.normcase(os.path.realpath(p))
        if rp.endswith(".lnk") and any(rp.startswith(r + os.sep) for r in roots):
            try:
                os.remove(p)
            except OSError:
                pass


def register_uninstall(install_dir, version, size_kb=0):
    """The entry in Settings → Apps, so Dock can be removed the usual Windows way."""
    exe = os.path.join(install_dir, "Dock.exe")
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, winreg.KEY_SET_VALUE) as k:
        for name, value in (("DisplayName", "Dock"), ("DisplayVersion", version), ("Publisher", "The_Histi"),
                            ("DisplayIcon", exe + ",0"), ("InstallLocation", install_dir),
                            ("UninstallString", f'"{exe}" --uninstall'),
                            ("URLInfoAbout", "https://github.com/szczesnycat/dock")):
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
        for name, value in (("NoModify", 1), ("NoRepair", 1), ("EstimatedSize", int(size_kb))):
            winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, value)


def unregister_uninstall():
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
    except OSError:
        pass


def delete_later(paths, tries=20):
    """A running exe can't delete its own folder: a hidden cmd keeps trying (about once a second, up to ~40 s)
    until the folders are gone, i.e. until we have exited and released our files. Paths go through environment
    variables read with delayed expansion (!X!), so even a path with & or % in it can't become a command.
    The command goes to cmd as ONE string: in list form Python would escape the inner quotes as \\" and cmd
    would not understand them."""
    env = dict(os.environ)
    steps = []
    for n, p in enumerate(paths):
        env[f"DOCK_DEL{n}"] = p
        steps.append(f'(if exist "!DOCK_DEL{n}!" rmdir /s /q "!DOCK_DEL{n}!" 2>nul)')   # () keeps each if apart
    body = " & ".join(steps)
    cmd = (f'for /l %i in (1,1,{int(tries)}) do ( {body} & ping -n 2 127.0.0.1 >nul )')
    subprocess.Popen(f'cmd /d /v:on /s /c "{cmd}"', env=env, creationflags=NO_WINDOW, close_fds=True)
