"""DockSetup.exe: one file, double-click, done. Puts Dock in %LOCALAPPDATA%\\Programs\\Dock (no admin), adds
shortcuts on the Desktop and in the Start menu, an entry in Settings → Apps, and starts Dock.
A running Dock is asked to close first, and the old copy stays until the new one is fully unpacked.

Made by The_Histi
"""
import os
import shutil
import subprocess
import sys
import threading
import time
import zipfile

import shell

INSTALL_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Programs", "Dock")
PIPE = r"\\.\pipe\DockByTheHisti"
MAX_UNPACKED = 2 * 2**30


class SetupError(Exception):
    pass


def payload():
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "Dock.zip")


def payload_version(zip_path):
    with zipfile.ZipFile(zip_path) as z:
        try:
            return z.read("VERSION").decode().strip()
        except KeyError:
            return "?"


def dock_running():
    """Dock holds this named mutex for its whole life (core.instance_lock)."""
    import ctypes
    k32 = ctypes.WinDLL("kernel32"); k32.OpenMutexW.restype = ctypes.c_void_p
    h = k32.OpenMutexW(0x00100000, False, "Local\\DockByTheHisti")
    if h:
        k32.CloseHandle(ctypes.c_void_p(h))
    return bool(h)


def ask_dock_to_quit(wait=20):
    """Dock listens on a local pipe; 'quit' closes it like «Выйти» in the tray. Then wait until it is gone."""
    if not dock_running():
        return
    try:
        with open(PIPE, "wb", buffering=0) as p:
            p.write(b"quit")
    except OSError:
        pass
    t = time.time()
    while time.time() - t < wait:
        if not dock_running():
            time.sleep(0.5)                           # let Windows release the files
            return
        time.sleep(0.3)
    raise SetupError("Dock не закрылся. Закрой его (значок в трее → «Выйти») и запусти установку ещё раз.")


def unpack(zip_path, dest, progress=lambda f: None):
    root = os.path.realpath(dest)
    with zipfile.ZipFile(zip_path) as z:
        infos = z.infolist()
        if sum(i.file_size for i in infos) > MAX_UNPACKED:
            raise SetupError("установщик повреждён")
        for n, i in enumerate(infos):
            target = os.path.realpath(os.path.join(dest, i.filename))
            if not (target == root or target.startswith(root + os.sep)):
                raise SetupError("установщик повреждён")
            z.extract(i, dest)
            progress((n + 1) / len(infos))


def version_key(v):
    out = []
    for part in str(v).lstrip("v").split("."):
        try:
            out.append(int(part))
        except ValueError:
            return None
    while out and out[-1] == 0:
        out.pop()
    return tuple(out)


def installed_version(dest):
    try:
        with open(os.path.join(dest, "VERSION"), encoding="ascii") as f:
            return f.read().strip()
    except OSError:
        return None


def swap(new, final, tries=20):
    old = final + ".old"
    shutil.rmtree(old, ignore_errors=True)
    for _ in range(tries):
        try:
            if os.path.exists(final):
                os.replace(final, old)
            os.replace(new, final)
            break
        except OSError:
            if not os.path.exists(final) and os.path.exists(old):
                os.replace(old, final)
            time.sleep(0.5)
    else:
        shutil.rmtree(new, ignore_errors=True)
        raise SetupError("папка Dock занята. Закрой Dock и окна Проводника с ней и запусти установку ещё раз.")
    shutil.rmtree(old, ignore_errors=True)


def install(zip_path=None, dest=INSTALL_DIR, progress=lambda f, msg: None, desktop=True, register=True):
    zip_path = zip_path or payload()
    have, mine = version_key(installed_version(dest) or ""), version_key(payload_version(zip_path))
    if have and mine and have > mine:                 # an old DockSetup found in Downloads must not downgrade
        raise SetupError(f"уже стоит Dock {installed_version(dest)}, а это установщик {payload_version(zip_path)}. "
                         "Скачай последнюю версию со страницы релизов.")
    progress(0.02, "Закрываю Dock, если он открыт…")
    ask_dock_to_quit()
    new = dest + ".new"
    shutil.rmtree(new, ignore_errors=True)
    progress(0.05, "Распаковываю…")
    try:
        unpack(zip_path, new, lambda f: progress(0.05 + 0.8 * f, "Распаковываю…"))
        if not os.path.isfile(os.path.join(new, "Dock.exe")):
            raise SetupError("установщик повреждён: нет Dock.exe")
    except (OSError, zipfile.BadZipFile) as e:
        shutil.rmtree(new, ignore_errors=True)
        raise SetupError(f"не получилось распаковать ({e.__class__.__name__})")
    except SetupError:
        shutil.rmtree(new, ignore_errors=True); raise
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    swap(new, dest)
    progress(0.9, "Ярлыки…")
    exe = os.path.join(dest, "Dock.exe")
    note = ""
    try:                                              # Dock is in place now: nothing below may fail the install
        links = [{"lnk": os.path.join(shell.folder("programs"), "Dock.lnk"), "target": exe,
                  "desc": "Программы The_Histi: установить, запустить, обновить"}]
        if desktop:
            links.append(dict(links[0], lnk=os.path.join(shell.folder("desktop"), "Dock.lnk")))
        shell.make_shortcuts(links)
    except (shell.ShellError, OSError) as e:
        note = f"Dock установлен, но ярлык не создался ({e}). Dock лежит в {dest}."
    if register:
        try:
            size = sum(os.path.getsize(os.path.join(r, f)) for r, _d, fs in os.walk(dest) for f in fs) // 1024
            shell.register_uninstall(dest, payload_version(zip_path), size)
        except OSError as e:
            note = note or f"Dock установлен, но в «Параметры → Приложения» не записался ({e})."
    progress(1.0, "Готово")
    return exe, note


def launch(exe):
    subprocess.Popen([exe, "--welcome"], cwd=os.path.dirname(exe), close_fds=True)


# --------------------------------------------------------------------------- small window
def gui():
    import tkinter as tk
    from tkinter import ttk

    bg, fg, muted, accent = "#0d1117", "#e7ebf0", "#8b97a6", "#4aa3ff"
    root = tk.Tk(); root.title("Установка Dock"); root.configure(bg=bg); root.resizable(False, False)
    try:
        root.iconbitmap(os.path.join(getattr(sys, "_MEIPASS", "."), "dock.ico"))
    except tk.TclError:
        pass
    w, h = 460, 190
    root.geometry(f"{w}x{h}+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 3}")
    tk.Label(root, text="◆ Dock", bg=bg, fg=fg, font=("Segoe UI Semibold", 18)).pack(anchor="w", padx=24, pady=(20, 2))
    msg = tk.Label(root, text="Ставлю Dock: ярлык будет на рабочем столе и в «Пуске».", bg=bg, fg=muted,
                   font=("Segoe UI", 10), wraplength=410, justify="left")
    msg.pack(anchor="w", padx=24)
    st = ttk.Style(); st.theme_use("clam")
    st.configure("D.Horizontal.TProgressbar", troughcolor="#1b222c", background=accent, bordercolor=bg,
                 lightcolor=accent, darkcolor=accent)
    bar = ttk.Progressbar(root, style="D.Horizontal.TProgressbar", length=410, maximum=1.0)
    bar.pack(padx=24, pady=(18, 8))
    btn = tk.Button(root, text="Закрыть", command=root.destroy, bg="#1b222c", fg=fg, relief="flat",
                    activebackground="#27303a", activeforeground=fg, padx=14, pady=4)
    state = {"p": 0.0, "msg": None, "done": None, "err": None}

    def work():
        try:
            state["done"] = install(progress=lambda f, m: state.update(p=f, msg=m))
        except SetupError as e:
            state["err"] = str(e)
        except Exception as e:                        # never leave the bar spinning forever
            state["err"] = f"{e.__class__.__name__}: {e}"

    def tick():
        bar["value"] = state["p"]
        if state["msg"]:
            msg["text"] = state["msg"]
        if state["err"]:
            msg.configure(text="Не получилось: " + state["err"], fg="#ff7b72"); btn.pack(anchor="e", padx=24)
            return
        if state["done"]:
            exe, note = state["done"]
            msg.configure(text=note or "Готово! Открываю Dock…", fg=fg)
            launch(exe)
            root.after(2500 if note else 900, root.destroy)
            return
        root.after(60, tick)

    threading.Thread(target=work, daemon=True).start()
    tick()
    root.mainloop()


if __name__ == "__main__":
    gui()
