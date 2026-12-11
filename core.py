"""Dock core: catalog, GitHub releases, verified install / update / uninstall, launch. No Qt here.

Made by The_Histi
"""
import ctypes
import hashlib
import json
import logging
import os
import shutil
import subprocess
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import winreg
import zipfile
from logging.handlers import RotatingFileHandler

import psutil

import shell

VERSION = "1.2.1"
UA = f"Dock/{VERSION} (+https://github.com/szczesnycat/dock)"

# The catalog is a plain JSON file. Today it lives in the GitHub repo; moving to an own server
# means changing CATALOG_URL (or %DOCK_CATALOG%) — nothing else.
CATALOG_URL = os.environ.get("DOCK_CATALOG",
                             "https://raw.githubusercontent.com/szczesnycat/dock/main/catalog.json")
API = os.environ.get("DOCK_API", "https://api.github.com")

DATA = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Dock")
APPS = os.path.join(DATA, "apps")
CACHE = os.path.join(DATA, "cache")
STATE = os.path.join(DATA, "installed.json")
SETTINGS = os.path.join(DATA, "settings.json")
DEFAULTS = {"tray": True, "auto_check": True, "autostart": False, "notified": {}, "told_tray": False,
            "desktop_icons": True}
# Where DockSetup.exe puts Dock (per user, no admin), like most per-user apps.
INSTALL_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Programs", "Dock")
CHECK_EVERY = 6 * 3600
NO_WINDOW = 0x08000000
for d in (APPS, CACHE):
    os.makedirs(d, exist_ok=True)

log = logging.getLogger("dock")
if not log.handlers:
    h = RotatingFileHandler(os.path.join(DATA, "dock.log"), maxBytes=512 * 1024, backupCount=1, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(h); log.setLevel(logging.INFO)

# Shipped inside Dock: works offline and on first start, before the online catalog is fetched.
BUILTIN = {"apps": [
    {"id": "tide", "name": "Tide", "repo": "szczesnycat/tide", "exe": "Tide/Tide.exe",
     "tagline": "Быстрый торрент-клиент без рекламы", "accent": "#4aa3ff",
     "about": "Минималистичный торрент-клиент: магнит-ссылки, очередь, ограничение скорости. "
              "Без рекламы, без встроенного «магазина», ничего лишнего.",
     "images": ["https://raw.githubusercontent.com/szczesnycat/tide/main/assets/screenshot.png"],
     "icon": "https://raw.githubusercontent.com/szczesnycat/tide/main/tide.ico"},
    {"id": "pulse", "name": "Pulse", "repo": "szczesnycat/pulse", "exe": "Pulse/Pulse.exe",
     "tagline": "FPS, 1% low и температуры поверх игры", "accent": "#ff6b4a",
     "about": "Оверлей поверх игры: FPS и 1% low через PresentMon, температуры и загрузка CPU и GPU, "
              "видеопамять, ОЗУ. Помогает понять, во что упирается игра.",
     "images": ["https://raw.githubusercontent.com/szczesnycat/pulse/main/assets/overlay_live.png",
                "https://raw.githubusercontent.com/szczesnycat/pulse/main/assets/launcher.png"],
     "icon": "https://raw.githubusercontent.com/szczesnycat/pulse/main/pulse.ico"},
    {"id": "zone", "name": "Zone", "repo": "szczesnycat/zone", "exe": "Zone/Zone.exe",
     "tagline": "Честный игровой режим: фон на паузу, всё с откатом", "accent": "#3ecf8e",
     "about": "Пока ты играешь, замораживает торрент и облака, даёт игре приоритет и схему питания, "
              "а после игры всё возвращает как было. Без чистки реестра и прочей магии.",
     "images": ["https://raw.githubusercontent.com/szczesnycat/zone/main/assets/home.png",
                "https://raw.githubusercontent.com/szczesnycat/zone/main/assets/boost.png"],
     "icon": "https://raw.githubusercontent.com/szczesnycat/zone/main/zone.ico"},
]}


# Who may publish apps through the catalog. The catalog can add apps only from these GitHub owners,
# and can never change where a built-in app comes from.
TRUSTED_OWNERS = {"szczesnycat"}
STATE_LOCK = threading.RLock()


class DockError(Exception):
    """A problem worth showing to the user as is (already in Russian)."""


class RateLimited(DockError):
    """GitHub's limit of 60 requests an hour without login."""


class Offline(DockError):
    """No network or the server is unreachable — temporary, worth retrying."""


# --------------------------------------------------------------------------- small helpers
def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)


def write_bytes(path, data):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """GitHub downloads redirect to its CDN: fine, but never from https down to plain http."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _allowed(newurl) or (req.full_url.startswith("https:") and not newurl.startswith("https:")):
            raise DockError("небезопасная переадресация: " + newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_SafeRedirect)


def _allowed(url):
    """Only HTTPS (plain http just for a local test server)."""
    u = urllib.parse.urlparse(url)
    return u.scheme == "https" or (u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost"))


def http(url, headers=None, timeout=10):
    if not _allowed(url):
        raise DockError("небезопасный адрес: " + url)
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    return _opener.open(req, timeout=timeout)


def drop_cache(name):
    for f in (name, name + ".meta"):
        try:
            os.remove(os.path.join(CACHE, f))
        except OSError:
            pass


def _cached_get(url, name):
    """GET with ETag: a 304 doesn't count against GitHub's 60 requests/hour. Falls back to the cache offline."""
    meta_path = os.path.join(CACHE, name + ".meta")
    body_path = os.path.join(CACHE, name)
    meta = read_json(meta_path, {})
    headers = {"If-None-Match": meta["etag"]} if meta.get("etag") and os.path.exists(body_path) else {}
    try:
        with http(url, headers) as r:
            data = r.read()
            write_bytes(body_path, data)                  # body first, then the ETag that vouches for it
            write_json(meta_path, {"etag": r.headers.get("ETag"), "time": time.time()})
            return data, True
    except urllib.error.HTTPError as e:
        limit = is_rate_limit(e.code, e.headers)
        if limit:
            note_rate_limit(e.headers)
        if e.code == 304:
            with open(body_path, "rb") as f:
                return f.read(), True
        if os.path.exists(body_path):
            log.warning("%s: HTTP %s, using cache", url, e.code)
            with open(body_path, "rb") as f:
                return f.read(), False
        if limit:
            raise RateLimited("GitHub временно ограничил запросы. Попробуй через несколько минут.")
        if e.code >= 500:
            raise Offline(f"сервер GitHub временно не отвечает ({e.code})")   # their outage: try again later
        raise DockError(f"сервер ответил {e.code}")
    except (urllib.error.URLError, OSError) as e:
        if os.path.exists(body_path):
            log.info("%s offline (%s), using cache", url, e)
            with open(body_path, "rb") as f:
                return f.read(), False
        raise Offline("нет интернета или сервер недоступен")


rate_reset = 0.0                                      # unix time GitHub's request limit comes back; 0 = not limited


def is_rate_limit(code, headers):
    """GitHub's limit, not any 403: a closed or blocked repo also answers 403 and must not wait an hour."""
    headers = headers or {}
    return code == 429 or (code == 403 and (headers.get("X-RateLimit-Remaining") == "0"
                                            or bool(headers.get("Retry-After"))))


def note_rate_limit(headers, now=None):
    """Remember when GitHub lets us ask again: Retry-After (seconds) or X-RateLimit-Reset (unix time)."""
    global rate_reset
    now = now or time.time()
    try:
        if headers.get("Retry-After"):
            at = now + float(headers["Retry-After"])
        elif headers.get("X-RateLimit-Reset"):
            at = float(headers["X-RateLimit-Reset"])
        else:
            at = now + 3600
    except (TypeError, ValueError):
        at = now + 3600
    rate_reset = min(max(at, now + 60), now + 65 * 60)   # sane bounds whatever the header says


def rate_limited(now=None):
    return rate_reset > (now or time.time())


# --------------------------------------------------------------------------- catalog
MAX_UNPACKED = 2 * 2**30                              # 2 GB: far above any hub app, stops zip bombs
REPO_RE = re.compile(r"^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$")
EXE_RE = re.compile(r"^[A-Za-z0-9 ._-]+(/[A-Za-z0-9 ._-]+)*\.exe$", re.I)


def _valid_app(a):
    need = ("id", "name", "repo", "exe")
    if not all(isinstance(a.get(k), str) and a[k] for k in need):
        return False
    if not re.fullmatch(r"[a-z0-9]{1,32}", a["id"]) or not REPO_RE.match(a["repo"]):
        return False
    if not EXE_RE.match(a["exe"]) or any(part in ("..", ".") for part in a["exe"].split("/")):
        return False
    if a["repo"].split("/")[0].lower() not in TRUSTED_OWNERS:
        return False
    for k in ("images", "icon"):                      # pictures: https only
        v = a.get(k)
        urls = v if isinstance(v, list) else [v] if v else []
        if any(not (isinstance(u, str) and u.startswith("https://")) for u in urls):
            return False
    return True


def catalog():
    """Online catalog merged over the built-in one. Returns (apps, online)."""
    apps = {a["id"]: dict(a) for a in BUILTIN["apps"]}
    online = False
    try:
        data, online = _cached_get(CATALOG_URL, "catalog.json")
        for a in json.loads(data).get("apps", []):
            if not (isinstance(a, dict) and _valid_app(a)):
                continue
            if a["id"] in apps:                       # built-in: texts and pictures may change, the source may not
                base = apps[a["id"]]
                a = {**a, "repo": base["repo"], "exe": base["exe"]}
            apps[a["id"]] = {**apps.get(a["id"], {}), **a}
    except ValueError as e:
        drop_cache("catalog.json"); log.warning("catalog unreadable: %s", e)
    except DockError as e:
        log.info("catalog: %s (built-in list used)", e)
    return list(apps.values()), online


# --------------------------------------------------------------------------- releases
def latest(app):
    """{'version', 'url', 'size', 'sha256', 'notes', 'date'} of the newest release with a win64 zip."""
    name = f"rel-{app['id']}.json"
    data, fresh = _cached_get(f"{API}/repos/{app['repo']}/releases/latest", name)
    try:
        rel = json.loads(data)
        rel["assets"]
    except (ValueError, KeyError, TypeError):
        drop_cache(name)                              # never keep a broken answer behind a valid ETag
        raise DockError("непонятный ответ GitHub")
    zips = [a for a in rel.get("assets", []) if a.get("name", "").lower().endswith("win64.zip")]
    if not zips:
        raise DockError("в последнем релизе нет сборки для Windows")
    z = zips[0]
    dg = z.get("digest") or ""
    sha = dg[7:].lower() if dg.lower().startswith("sha256:") and len(dg) == 71 else None
    if not sha:                                       # older releases: a separate .sha256 file
        side = [a for a in rel["assets"] if a.get("name") == z["name"] + ".sha256"]
        if side:
            try:
                with http(side[0]["browser_download_url"]) as r:
                    sha = r.read().decode("ascii", "ignore").split()[0].lower()
            except (DockError, OSError, IndexError):
                sha = None
    return {"version": str(rel.get("tag_name", "")).lstrip("vV"), "url": z["browser_download_url"],
            "size": z.get("size", 0), "sha256": sha, "notes": rel.get("body") or "",
            "date": (rel.get("published_at") or "")[:10], "fresh": fresh}


def newer(a, b):
    """True if version a is newer than b ('1.10' > '1.9')."""
    def key(v):
        v = re.split(r"[-+ ]", str(v).strip().lstrip("vV"), maxsplit=1)[0]     # '1.0.0-rc1' -> '1.0.0'
        out = []
        for p in v.split("."):
            n = re.match(r"\d*", p).group()
            out.append(int(n) if n else 0)
        while out and out[-1] == 0:                   # '1.2' == '1.2.0'
            out.pop()
        return out
    return key(a) > key(b)


# --------------------------------------------------------------------------- installed apps
def _load_state(tries=5):
    """installed.json, careful: a file briefly locked by an antivirus must never be mistaken for 'nothing
    installed' (writing that back would wipe the list). Missing -> {}; unreadable -> retry, then error;
    corrupt -> kept aside as .bad."""
    for attempt in range(tries):
        try:
            with open(STATE, encoding="utf-8") as f:
                st = json.load(f)
            return st if isinstance(st, dict) else {}
        except FileNotFoundError:
            return {}
        except ValueError:
            try:
                os.replace(STATE, STATE + ".bad")
            except OSError:
                pass
            log.warning("installed.json was corrupt, kept as installed.json.bad")
            return {}
        except OSError as e:
            log.info("installed.json busy (%s), try %d", e, attempt + 1)
            if attempt + 1 < tries:
                time.sleep(0.3)
    raise DockError("файл со списком программ занят — попробуй ещё раз через пару секунд")


def installed(quick=False):
    """quick: one try, no waiting (the window asks every few seconds and must never freeze)."""
    if quick:
        if not STATE_LOCK.acquire(blocking=False):
            return dict(_last_state)
        try:
            return _remember(_load_state(tries=1))
        except DockError:
            return dict(_last_state)
        finally:
            STATE_LOCK.release()
    with STATE_LOCK:
        try:
            return _remember(_load_state())
        except DockError:
            return dict(_last_state)                  # reading only: nothing gets written from this


_last_state = {}


def _remember(st):
    global _last_state
    _last_state = dict(st)
    return st


def adopt(apps):
    """Apps whose folder and exe exist but which aren't on record (e.g. installed.json was corrupt):
    put them back with an unknown version, so the next check offers an update instead of 'Install'."""
    st = installed()
    lost = [a for a in apps if a["id"] not in st and os.path.isfile(exe_path(a))]
    if lost:
        def put(s):
            for a in lost:
                s.setdefault(a["id"], {"version": "?", "sha256": None, "time": time.time(),
                                       "last_run": None, "played": 0})
        try:
            update_state(put); log.info("adopted %s", [a["id"] for a in lost])
        except DockError:
            pass


def update_state(fn):
    """Read-modify-write of installed.json under one lock (the install thread and the GUI both write)."""
    with STATE_LOCK:
        st = _load_state()                            # raises instead of returning a fake empty list
        fn(st)
        write_json(STATE, st)
        return st


def _replace(src, dst, app):
    """Folder rename with retries: Defender scanning fresh files or an Explorer window can hold them for a
    moment. Only if it keeps failing, tell the user what may be holding them."""
    for attempt in range(6):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == 5:
                raise DockError(f"файлы {app['name']} заняты — закрой программу и окна Проводника с её папкой, "
                                "потом попробуй снова")
            time.sleep(0.5)


def present(app):
    """Installed AND the exe is still there (an antivirus or the user may have removed it)."""
    return app["id"] in installed() and os.path.isfile(exe_path(app))


def app_dir(app_id):
    return os.path.join(APPS, app_id)


def exe_path(app):
    return os.path.join(app_dir(app["id"]), *app["exe"].split("/"))


def running(app):
    """Processes started from this app's folder. A process we may not inspect (e.g. an app running
    as admin) but with the same exe name counts as running too — better to ask to close it than to break it."""
    return running_map([app]).get(app["id"], [])


def running_map(apps):
    """One pass over all processes for many apps: {app_id: [processes]}."""
    roots = {a["id"]: os.path.normcase(app_dir(a["id"])) + os.sep for a in apps}
    names = {a["id"]: a["exe"].split("/")[-1].lower() for a in apps}
    out = {}
    for p in psutil.process_iter(["exe", "name"]):
        exe, name = p.info["exe"], (p.info["name"] or "").lower()
        for app_id, root in roots.items():
            if (exe and os.path.normcase(exe).startswith(root)) or (not exe and name == names[app_id]):
                out.setdefault(app_id, []).append(p)
    return out


def repair():
    """After a crash in the middle of an update: put the previous version back, drop half-made folders."""
    try:
        entries = os.listdir(APPS)
    except OSError:
        return
    for e in entries:
        path = os.path.join(APPS, e)
        if e.endswith(".old") and not os.path.exists(path[:-4]):
            try:
                os.replace(path, path[:-4]); log.info("repair: restored %s", e[:-4])
            except OSError as err:
                log.warning("repair %s: %s", e, err)
        elif e.endswith((".new", ".del")) or (e.endswith(".old") and os.path.exists(path[:-4])):
            shutil.rmtree(path, ignore_errors=True)
    for f in os.listdir(CACHE):
        if f.endswith((".part", ".tmp")):
            _rm(os.path.join(CACHE, f))


def _safe_extract(zip_path, dest):
    """Refuses absolute paths and '..' (zip-slip)."""
    root = os.path.realpath(dest)
    with zipfile.ZipFile(zip_path) as z:
        infos = z.infolist()
        if len(infos) > 20000 or sum(i.file_size for i in infos) > MAX_UNPACKED:
            raise DockError("архив подозрительно большой после распаковки — не ставлю")
        for info in infos:
            target = os.path.realpath(os.path.join(dest, info.filename))
            if not (target == root or target.startswith(root + os.sep)):
                raise DockError("архив повреждён или подделан: файл вне папки программы")
        z.extractall(dest)


def app_shortcuts(app, desktop):
    """Start menu always, Desktop if wanted. Returns the .lnk paths made; a failure never breaks an install."""
    exe = exe_path(app)
    name = shell.safe_name(app.get("name"), app["id"])
    links = [{"lnk": os.path.join(shell.folder("programs"), name + ".lnk"), "target": exe, "desc": app.get("tagline", "")}]
    if desktop:
        links.append({"lnk": os.path.join(shell.folder("desktop"), name + ".lnk"), "target": exe,
                      "desc": app.get("tagline", "")})
    return shell.make_shortcuts(links)


def ensure_shortcuts(apps, desktop):
    """«Ярлыки для всех программ»: make the missing ones for everything installed. Returns how many were made."""
    st = installed(); made = {}
    for a in apps:
        if a["id"] in st and os.path.isfile(exe_path(a)):
            have = [p for p in st[a["id"]].get("shortcuts", []) if os.path.isfile(p)]
            name = shell.safe_name(a.get("name"), a["id"])
            want = [os.path.join(shell.folder("programs"), name + ".lnk")]
            if desktop:
                want.append(os.path.join(shell.folder("desktop"), name + ".lnk"))
            if [w for w in want if not os.path.isfile(w)]:
                made[a["id"]] = sorted(set(have) | set(app_shortcuts(a, desktop)))

    def put(s):
        for k, v in made.items():
            if k in s:
                s[k]["shortcuts"] = v
    if made:
        update_state(put)
    return len(made)


def install(app, rel, progress=None, cancelled=lambda: False, shortcuts=None):
    """shortcuts: None = none (tests, updates), False = Start menu only, True = Start menu + Desktop."""
    """Download -> check SHA-256 -> unpack next to the old version -> swap. The old version stays until
    the new one is fully ready, so a failure at any step leaves the app as it was."""
    if not rel.get("sha256"):
        raise DockError("у релиза нет контрольной суммы — ставить вслепую не буду")
    if running(app):
        raise DockError(f"{app['name']} сейчас запущен — закрой его и попробуй снова")
    part = os.path.join(CACHE, f"{app['id']}-{rel['sha256'][:16]}.zip.part")
    h = hashlib.sha256()
    done = 0
    try:
        with http(rel["url"], timeout=20) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or rel.get("size") or 0)
            while True:
                if cancelled():
                    raise DockError("отменено")
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk); h.update(chunk); done += len(chunk)
                if progress:
                    progress(done, total)
    except (urllib.error.URLError, OSError) as e:
        _rm(part)
        raise DockError(f"загрузка оборвалась ({e.__class__.__name__}) — попробуй ещё раз")
    except DockError:
        _rm(part); raise
    if h.hexdigest() != rel["sha256"]:
        _rm(part)
        log.warning("%s: sha256 mismatch %s != %s", app["id"], h.hexdigest(), rel["sha256"])
        raise DockError("файл не совпал с контрольной суммой GitHub — не ставлю. Попробуй ещё раз")
    final, new, old = app_dir(app["id"]), app_dir(app["id"]) + ".new", app_dir(app["id"]) + ".old"
    for d in (new, old):
        shutil.rmtree(d, ignore_errors=True)
    try:
        _safe_extract(part, new)
        if not os.path.isfile(os.path.join(new, *app["exe"].split("/"))):
            raise DockError("в архиве нет " + app["exe"])
        if running(app):                              # started while we were downloading
            raise DockError(f"{app['name']} запустили во время загрузки — закрой его и попробуй снова")
        if os.path.exists(final):
            _replace(final, old, app)                 # fails if any file inside is in use
        try:
            _replace(new, final, app)
        except DockError:
            if not os.path.exists(final) and os.path.exists(old):
                os.replace(old, final)                # put the previous version back
            raise
    except (OSError, zipfile.BadZipFile) as e:
        shutil.rmtree(new, ignore_errors=True)
        if not os.path.exists(final) and os.path.exists(old):
            os.replace(old, final)                    # put the previous version back
        raise DockError(f"не получилось распаковать ({e.__class__.__name__})")
    except DockError:
        shutil.rmtree(new, ignore_errors=True); raise
    finally:
        _rm(part)
    shutil.rmtree(old, ignore_errors=True)
    first = app["id"] not in installed()
    links = []
    if first and shortcuts is not None:               # an update keeps whatever the user did with the old ones
        try:
            links = app_shortcuts(app, shortcuts)
        except shell.ShellError as e:
            log.warning("%s: %s", app["id"], e)

    def put(st):
        prev = st.get(app["id"], {})
        st[app["id"]] = {"version": rel["version"], "sha256": rel["sha256"], "time": time.time(),
                         "last_run": prev.get("last_run"), "played": prev.get("played", 0),
                         "shortcuts": prev.get("shortcuts", []) + links}
    try:
        update_state(put)
    except DockError as e:                            # files are in place; the record catches up via adopt()
        log.warning("installed %s but could not record it: %s", app["id"], e)
    log.info("installed %s %s", app["id"], rel["version"])


def uninstall(app):
    if running(app):
        raise DockError(f"{app['name']} сейчас запущен — закрой его и попробуй снова")
    d = app_dir(app["id"])
    if os.path.exists(d):
        _replace(d, d + ".del", app)                  # a folder with a file in use can't be renamed: nothing broken
        shutil.rmtree(d + ".del", ignore_errors=True)
    shell.remove_shortcuts(installed().get(app["id"], {}).get("shortcuts"))
    update_state(lambda st: st.pop(app["id"], None))
    log.info("uninstalled %s", app["id"])


def launch(app):
    exe = exe_path(app)
    if not os.path.isfile(exe):
        raise DockError("программа не найдена — переустанови её")
    if running(app):
        return None
    p = subprocess.Popen([exe], cwd=os.path.dirname(exe), close_fds=True)

    def mark(st):
        if app["id"] in st:
            st[app["id"]]["last_run"] = time.time()
    try:
        update_state(mark)
    except DockError:
        pass                                          # it started; only the 'last run' date is missed
    return p


def add_played(app_id, seconds):
    def add(st):
        if app_id in st:
            st[app_id]["played"] = st[app_id].get("played", 0) + int(seconds)
    update_state(add)


def instance_lock(name="Local\\DockByTheHisti"):
    """Named mutex: one Dock at a time. Returns a handle to keep, or None."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    h = k32.CreateMutexW(None, False, name)
    if not h or ctypes.get_last_error() == 183:
        if h:
            k32.CloseHandle(ctypes.c_void_p(h))
        return None
    return h


# --------------------------------------------------------------------------- settings / autostart
def settings():
    s = dict(DEFAULTS)
    got = read_json(SETTINGS, {})
    if isinstance(got, dict):
        s.update({k: v for k, v in got.items() if k in DEFAULTS and type(v) is type(DEFAULTS[k])})
    return s


def save_settings(s):
    write_json(SETTINGS, {k: s[k] for k in DEFAULTS if k in s})


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def autostart_command():
    """Only the built Dock.exe can start with Windows (not 'python app.py')."""
    return f'"{sys.executable}" --tray' if getattr(sys, "frozen", False) else None


def get_autostart():
    """On only if the Run entry points at THIS Dock.exe (a moved or deleted Dock doesn't count)."""
    cmd = autostart_command()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return bool(cmd) and winreg.QueryValueEx(k, "Dock")[0] == cmd
    except OSError:
        return False


def fix_autostart(wanted):
    """At start: if the user wants autostart but Dock was moved, point the entry at the new place."""
    if wanted and autostart_command() and not get_autostart():
        set_autostart(True); log.info("autostart re-pointed to %s", sys.executable)


def set_autostart(on):
    cmd = autostart_command()
    if on and not cmd:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, "Dock", 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(k, "Dock")
                except FileNotFoundError:
                    pass
        return True
    except OSError as e:
        log.warning("autostart: %s", e)
        return False


def installed_by_setup():
    """True when this is the copy DockSetup.exe put in %LOCALAPPDATA%\\Programs\\Dock."""
    return getattr(sys, "frozen", False) and \
        os.path.normcase(os.path.dirname(os.path.realpath(sys.executable))) == os.path.normcase(os.path.realpath(INSTALL_DIR))


def remove_dock(apps):
    """«Удалить Dock целиком»: programs, their shortcuts, autostart, Dock's own shortcuts and Apps entry, then
    (after exit) its folders. Stops at the first program that can't be removed, so nothing is half-gone."""
    known = {a["id"]: a for a in apps}
    for app_id in list(installed()):                  # everything recorded, even apps the catalog no longer lists
        if not re.fullmatch(r"[a-z0-9]{1,32}", str(app_id)):
            continue                                  # a damaged record never becomes a path
        uninstall(known.get(app_id) or {"id": app_id, "name": app_id, "exe": "?/?.exe"})
    set_autostart(False)
    for kind in shell.FOLDERS:
        try:
            shell.remove_shortcuts([os.path.join(shell.folder(kind), "Dock.lnk")])
        except shell.ShellError:
            pass
    shell.unregister_uninstall()
    log.info("Dock removed")
    later = [DATA] + ([INSTALL_DIR] if installed_by_setup() else [])
    shell.delete_later(later)


REMIND_AFTER = 3 * 86400


def new_updates(found, notified, now=None):
    """{app_id: version} to announce: a version not announced yet, or announced over 3 days ago and
    still not installed. notified holds 'version|unix time'."""
    now = now or time.time()
    out = {}
    for k, v in found.items():
        ver, _, ts = str(notified.get(k, "")).partition("|")
        try:
            ts = float(ts)
        except ValueError:
            ts = 0.0
        if ver != v or now - ts > REMIND_AFTER:
            out[k] = v
    return out


def open_folder(path):
    os.startfile(path)  # noqa: S606 — a folder we created ourselves


def _rm(path):
    try:
        os.remove(path)
    except OSError:
        pass


def cache_image(url):
    """Download an image once; returns a local path or None."""
    name = hashlib.sha1(url.encode()).hexdigest()[:16] + os.path.splitext(urllib.parse.urlparse(url).path)[1][:5]
    path = os.path.join(CACHE, "img-" + name)
    if os.path.exists(path):
        return path
    try:
        with http(url) as r:
            data = r.read(8 * 2**20)
        write_bytes(path, data)
        return path
    except (DockError, OSError):
        return None
