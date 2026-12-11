"""Dock tests against a local fake GitHub (no internet, no windows). Run: python tests/test_dock.py"""
import hashlib
import http.server
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile

ROUTES = {}                                           # path -> (status, bytes, headers)
HITS = []


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        HITS.append(self.path)
        code, body, headers = ROUTES.get(self.path, (404, b"{}", {}))
        etag = headers.get("ETag")
        if etag and self.headers.get("If-None-Match") == etag:
            self.send_response(304); self.end_headers(); return
        self.send_response(code)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{server.server_port}"

os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(prefix="dock-test-")   # never touch the real Dock folder
os.environ["DOCK_API"] = BASE + "/api"
os.environ["DOCK_CATALOG"] = BASE + "/catalog.json"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import core  # noqa: E402

PY = os.path.dirname(getattr(sys, "_base_executable", sys.executable))
APP = {"id": "fake", "name": "Fake", "repo": "test/fake", "exe": "Fake/Fake.exe"}
core.TRUSTED_OWNERS.add("test")


def make_zip(version, with_exe=True, evil=False):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        if with_exe:                                  # a renamed python.exe: a real exe we can run hidden
            z.write(os.path.join(PY, "python.exe"), "Fake/Fake.exe")
            for dll in ("python312.dll", "python3.dll", "vcruntime140.dll"):
                if os.path.exists(os.path.join(PY, dll)):
                    z.write(os.path.join(PY, dll), "Fake/" + dll)
        z.writestr("Fake/version.txt", version)
        if evil:
            z.writestr("../../evil.txt", "pwned")
    return buf.getvalue()


def publish(version, data, digest=True, sidecar=False, wrong=False):
    sha = hashlib.sha256(data).hexdigest()
    if wrong:
        sha = "0" * 64
    name = f"Fake-v{version}-win64.zip"
    ROUTES[f"/dl/{name}"] = (200, data, {})
    assets = [{"name": name, "size": len(data), "browser_download_url": f"{BASE}/dl/{name}",
               "digest": f"sha256:{sha}" if digest else None}]
    if sidecar:
        ROUTES[f"/dl/{name}.sha256"] = (200, f"{sha}  {name}\n".encode(), {})
        assets.append({"name": name + ".sha256", "browser_download_url": f"{BASE}/dl/{name}.sha256"})
    ROUTES["/api/repos/test/fake/releases/latest"] = (
        200, json.dumps({"tag_name": f"v{version}", "assets": assets, "body": "notes", "published_at": "2026-12-11"}
                        ).encode(), {"ETag": f'"{version}-{digest}-{sidecar}-{wrong}"'})


def reset():
    ROUTES.clear()
    shutil.rmtree(core.DATA, ignore_errors=True)
    for d in (core.APPS, core.CACHE):
        os.makedirs(d, exist_ok=True)


def installed_version():
    with open(os.path.join(core.app_dir("fake"), "Fake", "version.txt")) as f:
        return f.read()


class Install(unittest.TestCase):
    def setUp(self):
        reset()

    def test_install_and_verify(self):
        publish("1.0", make_zip("1.0"))
        rel = core.latest(APP)
        seen = []
        core.install(APP, rel, progress=lambda d, t: seen.append((d, t)))
        self.assertTrue(os.path.isfile(core.exe_path(APP)))
        self.assertEqual(core.installed()["fake"]["version"], "1.0")
        self.assertTrue(seen and seen[-1][0] == seen[-1][1])          # progress reached 100%
        self.assertEqual([f for f in os.listdir(core.CACHE) if f.endswith(".part")], [])

    def test_wrong_checksum_refused(self):
        publish("1.0", make_zip("1.0"), wrong=True)
        with self.assertRaisesRegex(core.DockError, "контрольной суммой"):
            core.install(APP, core.latest(APP))
        self.assertFalse(os.path.exists(core.app_dir("fake")))
        self.assertNotIn("fake", core.installed())
        self.assertEqual([f for f in os.listdir(core.CACHE) if f.endswith(".part")], [])

    def test_no_checksum_refused_but_sidecar_accepted(self):
        publish("1.0", make_zip("1.0"), digest=False)
        with self.assertRaisesRegex(core.DockError, "контрольной суммы"):
            core.install(APP, core.latest(APP))
        publish("1.0", make_zip("1.0"), digest=False, sidecar=True)
        core.install(APP, core.latest(APP))
        self.assertEqual(core.installed()["fake"]["version"], "1.0")

    def test_update_replaces_old_version(self):
        publish("1.0", make_zip("1.0")); core.install(APP, core.latest(APP))
        publish("1.1", make_zip("1.1")); rel = core.latest(APP)
        self.assertTrue(core.newer(rel["version"], core.installed()["fake"]["version"]))
        core.install(APP, rel)
        self.assertEqual(installed_version(), "1.1")
        self.assertFalse(os.path.exists(core.app_dir("fake") + ".old"))
        self.assertFalse(os.path.exists(core.app_dir("fake") + ".new"))

    def test_broken_update_keeps_old_version(self):
        publish("1.0", make_zip("1.0")); core.install(APP, core.latest(APP))
        publish("1.1", make_zip("1.1", with_exe=False))
        with self.assertRaises(core.DockError):
            core.install(APP, core.latest(APP))
        self.assertEqual(installed_version(), "1.0")
        self.assertEqual(core.installed()["fake"]["version"], "1.0")

    def test_zip_slip_refused(self):
        publish("1.0", make_zip("1.0", evil=True))
        with self.assertRaisesRegex(core.DockError, "подделан"):
            core.install(APP, core.latest(APP))
        self.assertFalse(os.path.exists(os.path.join(core.DATA, "evil.txt")))
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(core.DATA), "evil.txt")))

    def test_cancel(self):
        publish("1.0", make_zip("1.0"))
        with self.assertRaisesRegex(core.DockError, "отменено"):
            core.install(APP, core.latest(APP), cancelled=lambda: True)
        self.assertFalse(os.path.exists(core.app_dir("fake")))


class Safety(unittest.TestCase):
    def setUp(self):
        reset()
        publish("1.0", make_zip("1.0")); core.install(APP, core.latest(APP))

    def test_state_survives_parallel_writes(self):
        stop = time.time() + 1.5

        def hammer():
            while time.time() < stop:
                core.add_played("fake", 1)
        threads = [threading.Thread(target=hammer) for _ in range(3)]
        for t in threads:
            t.start()
        publish("1.1", make_zip("1.1")); core.install(APP, core.latest(APP))   # install writes meanwhile
        for t in threads:
            t.join()
        st = core.installed()["fake"]
        self.assertEqual(st["version"], "1.1")
        self.assertGreater(st["played"], 0)

    def test_locked_folder_not_destroyed(self):
        f = open(os.path.join(core.app_dir("fake"), "Fake", "version.txt"))   # a file in use, like a running exe
        try:
            with self.assertRaisesRegex(core.DockError, "заняты"):
                core.uninstall(APP)
            self.assertTrue(os.path.isfile(core.exe_path(APP)))                # nothing half-deleted
            self.assertIn("fake", core.installed())
            publish("1.1", make_zip("1.1"))
            with self.assertRaisesRegex(core.DockError, "заняты"):
                core.install(APP, core.latest(APP))
            self.assertEqual(installed_version(), "1.0")
        finally:
            f.close()

    def test_repair_after_crash_between_renames(self):
        d = core.app_dir("fake")
        os.replace(d, d + ".old")                                          # crash right after the first rename
        os.makedirs(d + ".new")
        core.repair()
        self.assertTrue(os.path.isfile(core.exe_path(APP)))
        self.assertFalse(os.path.exists(d + ".old")); self.assertFalse(os.path.exists(d + ".new"))


class Busy(unittest.TestCase):
    """Antivirus and Explorer briefly hold files: Dock must retry, never wipe or half-delete."""
    def setUp(self):
        reset()
        publish("1.0", make_zip("1.0")); core.install(APP, core.latest(APP))
        self.real_open, self.real_replace = core.__builtins__["open"], os.replace

    def tearDown(self):
        core.open = self.real_open
        if hasattr(core, "open"):
            del core.open
        os.replace = self.real_replace

    def _busy_state(self, times):
        left = [times]

        def fake(path, *a, **k):
            if path == core.STATE and left[0] > 0:
                left[0] -= 1
                raise PermissionError(13, "busy")
            return self.real_open(path, *a, **k)
        core.open = fake

    def test_briefly_locked_state_is_retried_not_wiped(self):
        self._busy_state(2)
        core.add_played("fake", 5)
        del core.open
        self.assertEqual(core.installed()["fake"]["played"], 5)
        self.assertEqual(core.installed()["fake"]["version"], "1.0")

    def test_locked_state_refuses_to_write(self):
        self._busy_state(99)
        with self.assertRaisesRegex(core.DockError, "занят"):
            core.add_played("fake", 5)
        del core.open
        self.assertIn("fake", core.installed())                           # list not wiped

    def test_corrupt_state_kept_aside_and_apps_adopted(self):
        with open(core.STATE, "w") as f:
            f.write('{"fake": {"vers')
        self.assertEqual(core.installed(), {})
        self.assertTrue(os.path.exists(core.STATE + ".bad"))
        core.adopt([APP])                                                  # the folder is still there
        self.assertEqual(core.installed()["fake"]["version"], "?")
        self.assertTrue(core.newer(core.latest(APP)["version"], "?"))       # -> offered as an update

    def test_quick_read_never_waits(self):
        core.write_json(core.STATE, {"fake": {"version": "1.0"}})
        core.installed()                                                   # seen once
        self._busy_state(99)
        t = time.time()
        st = core.installed(quick=True)
        self.assertLess(time.time() - t, 0.2)
        self.assertIn("fake", st)                                          # last known list, not empty

    def test_install_succeeds_even_if_record_is_busy(self):
        publish("1.1", make_zip("1.1"))
        rel = core.latest(APP)
        self._busy_state(99)
        core.install(APP, rel)                                             # no error: files are in place
        del core.open
        self.assertEqual(installed_version(), "1.1")

    def test_rename_retried_when_briefly_busy(self):
        fails = [2]

        def flaky(src, dst):
            if os.path.isdir(src) and fails[0] > 0:
                fails[0] -= 1
                raise PermissionError(5, "busy")
            return self.real_replace(src, dst)
        os.replace = flaky
        publish("1.1", make_zip("1.1")); core.install(APP, core.latest(APP))
        os.replace = self.real_replace
        self.assertEqual(installed_version(), "1.1")

    def test_zip_bomb_refused(self):
        old = core.MAX_UNPACKED; core.MAX_UNPACKED = 1000
        try:
            publish("1.1", make_zip("1.1"))
            with self.assertRaisesRegex(core.DockError, "большой"):
                core.install(APP, core.latest(APP))
            self.assertEqual(installed_version(), "1.0")
        finally:
            core.MAX_UNPACKED = old


class Settings(unittest.TestCase):
    def setUp(self):
        reset()

    def test_settings_defaults_and_bad_values(self):
        self.assertEqual(core.settings()["tray"], True)
        with open(core.SETTINGS, "w") as f:
            json.dump({"tray": "yes", "auto_check": False, "evil": 1}, f)      # wrong type and unknown key
        s = core.settings()
        self.assertTrue(s["tray"]); self.assertFalse(s["auto_check"]); self.assertNotIn("evil", s)

    def test_update_notified_once_per_version(self):
        now = 1_000_000_000
        notified = {}
        self.assertEqual(core.new_updates({"zone": "1.3"}, notified, now), {"zone": "1.3"})
        notified["zone"] = f"1.3|{now}"
        self.assertEqual(core.new_updates({"zone": "1.3"}, notified, now + 3600), {})          # said once
        self.assertEqual(core.new_updates({"zone": "1.4"}, notified, now + 3600), {"zone": "1.4"})
        self.assertEqual(core.new_updates({"zone": "1.3"}, notified, now + 4 * 86400), {"zone": "1.3"})  # reminder
        self.assertEqual(core.new_updates({"zone": "1.3"}, {"zone": "garbage"}, now), {"zone": "1.3"})

    def test_autostart_needs_built_exe(self):
        self.assertIsNone(core.autostart_command())                        # running from source
        self.assertFalse(core.set_autostart(True))                         # so nothing is written
        self.assertFalse(core.get_autostart())

    def test_rate_limit_reset_time(self):
        now = 1_000_000
        core.note_rate_limit({"X-RateLimit-Reset": str(now + 1200)}, now)
        self.assertEqual(core.rate_reset, now + 1200)
        core.note_rate_limit({"Retry-After": "5"}, now)
        self.assertEqual(core.rate_reset, now + 60)                        # at least a minute
        core.note_rate_limit({"X-RateLimit-Reset": str(now + 99999)}, now)
        self.assertEqual(core.rate_reset, now + 65 * 60)                   # never more than 65 min
        core.note_rate_limit({"Retry-After": "junk"}, now)
        self.assertEqual(core.rate_reset, now + 3600)
        core.rate_reset = 0
        self.assertTrue(core.is_rate_limit(403, {"X-RateLimit-Remaining": "0"}))
        self.assertTrue(core.is_rate_limit(429, {}))
        self.assertFalse(core.is_rate_limit(403, {"X-RateLimit-Remaining": "41"}))   # blocked repo, not a limit
        self.assertFalse(core.is_rate_limit(404, {"Retry-After": "5"}))

    def test_autostart_follows_moved_exe(self):
        real = core.autostart_command; vals = {}
        core.winreg_backup = core.winreg
        class FakeKey:
            def __enter__(self): return self
            def __exit__(self, *a): pass
        class FakeReg:
            HKEY_CURRENT_USER = 0; KEY_SET_VALUE = 0; REG_SZ = 1
            def OpenKey(self, *a): return FakeKey()
            def QueryValueEx(self, k, n):
                if n not in vals: raise FileNotFoundError
                return vals[n], 1
            def SetValueEx(self, k, n, _r, _t, v): vals[n] = v
            def DeleteValue(self, k, n): vals.pop(n)
        core.winreg = FakeReg()
        try:
            core.autostart_command = lambda: '"D:\\Old\\Dock.exe" --tray'
            self.assertTrue(core.set_autostart(True)); self.assertTrue(core.get_autostart())
            core.autostart_command = lambda: '"E:\\Games\\Dock\\Dock.exe" --tray'   # the user moved Dock
            self.assertFalse(core.get_autostart())                         # old entry points to nowhere
            core.fix_autostart(True)
            self.assertTrue(core.get_autostart()); self.assertIn("E:", vals["Dock"])
        finally:
            core.winreg = core.winreg_backup; core.autostart_command = real


class Running(unittest.TestCase):
    def setUp(self):
        reset()
        publish("1.0", make_zip("1.0")); core.install(APP, core.latest(APP))
        env = dict(os.environ, PYTHONHOME=sys.base_prefix)
        self.p = subprocess.Popen([core.exe_path(APP), "-c", "import time; time.sleep(30)"], env=env,
                                  creationflags=core.NO_WINDOW)
        time.sleep(1)

    def tearDown(self):
        self.p.kill(); self.p.wait()

    def test_running_app_is_detected_and_protected(self):
        self.assertEqual([p.pid for p in core.running(APP)], [self.p.pid])
        publish("1.1", make_zip("1.1"))
        with self.assertRaisesRegex(core.DockError, "запущен"):
            core.install(APP, core.latest(APP))
        with self.assertRaisesRegex(core.DockError, "запущен"):
            core.uninstall(APP)
        self.assertEqual(installed_version(), "1.0")
        self.p.kill(); self.p.wait(); time.sleep(0.5)
        core.uninstall(APP)
        self.assertFalse(os.path.exists(core.app_dir("fake")))
        self.assertNotIn("fake", core.installed())


class Network(unittest.TestCase):
    def setUp(self):
        reset()

    def test_catalog_validation_and_offline_cache(self):
        good = {"id": "extra", "name": "Extra", "repo": "szczesnycat/extra", "exe": "E/E.exe"}
        bad = [{"id": "x", "name": "X", "repo": "szczesnycat/b", "exe": "../evil.exe"},
               {"id": "../y", "name": "Y", "repo": "szczesnycat/b", "exe": "Y.exe"},
               {"id": "z", "name": "Z", "repo": "nope", "exe": "Z.exe"},
               {"id": "w", "name": "W", "repo": "szczesnycat/b", "exe": "C:evil.exe"},
               {"id": "v", "name": "V", "repo": "stranger/b", "exe": "V/V.exe"},        # not a trusted owner
               {"id": "u", "name": "U", "repo": "szczesnycat/b", "exe": "U/U.exe", "icon": "http://x/i.ico"}]
        ROUTES["/catalog.json"] = (200, json.dumps({"apps": [good] + bad}).encode(), {"ETag": '"c1"'})
        apps, online = core.catalog()
        ids = {a["id"] for a in apps}
        self.assertTrue(online)
        self.assertIn("extra", ids); self.assertIn("zone", ids)          # built-ins are always there
        self.assertFalse(ids & {"x", "../y", "z", "w", "v", "u"})
        HITS.clear(); core.catalog()                                       # second time: 304 from ETag
        self.assertEqual(HITS, ["/catalog.json"])
        ROUTES.clear()                                                     # "server down": 404 everywhere
        apps, online = core.catalog()
        self.assertFalse(online); self.assertIn("extra", {a["id"] for a in apps})

    def test_catalog_cannot_redirect_builtin_apps(self):
        evil = {"id": "zone", "name": "Zone", "repo": "szczesnycat/fakezone", "exe": "Zone/Evil.exe",
                "tagline": "новый текст"}
        ROUTES["/catalog.json"] = (200, json.dumps({"apps": [evil]}).encode(), {})
        zone = next(a for a in core.catalog()[0] if a["id"] == "zone")
        self.assertEqual((zone["repo"], zone["exe"]), ("szczesnycat/zone", "Zone/Zone.exe"))
        self.assertEqual(zone["tagline"], "новый текст")                  # texts may still be updated

    def test_truncated_cache_is_dropped(self):
        publish("1.0", make_zip("1.0")); core.latest(APP)
        with open(os.path.join(core.CACHE, "rel-fake.json"), "wb") as f:
            f.write(b'{"tag_name": "v1.0", "ass')                         # cut off mid-write
        with self.assertRaises(core.DockError):                            # 304 + broken body: refused...
            core.latest(APP)
        self.assertEqual(core.latest(APP)["version"], "1.0")               # ...and fetched clean next time

    def test_release_offline_uses_cache(self):
        publish("1.0", make_zip("1.0")); core.latest(APP)
        ROUTES.clear()
        rel = core.latest(APP)
        self.assertEqual(rel["version"], "1.0"); self.assertFalse(rel["fresh"])

    def test_plain_http_refused(self):
        with self.assertRaisesRegex(core.DockError, "небезопасный"):
            core.http("http://example.com/x")

    def test_versions(self):
        self.assertTrue(core.newer("1.10", "1.9"))
        self.assertTrue(core.newer("1.2", "1.1.9"))
        self.assertFalse(core.newer("1.0", "1.0"))
        self.assertFalse(core.newer("v1.0", "1.0"))
        self.assertFalse(core.newer("1.2.0", "1.2"))
        self.assertFalse(core.newer("1.0.0-rc1", "1.0"))


class Shortcuts(unittest.TestCase):
    """Real .lnk files, but in temp folders standing in for the Desktop and the Start menu."""
    def setUp(self):
        reset()
        root = tempfile.mkdtemp(prefix="dock-lnk-")
        self.desk, self.progs = os.path.join(root, "Desktop"), os.path.join(root, "Programs")
        for d in (self.desk, self.progs):
            os.makedirs(d)
        core.shell.override.update(desktop=self.desk, programs=self.progs)

    def tearDown(self):
        core.shell.override.clear()

    def test_first_install_makes_shortcuts_uninstall_removes(self):
        publish("1.0", make_zip("1.0"))
        core.install(APP, core.latest(APP), shortcuts=True)
        lnk = [os.path.join(self.desk, "Fake.lnk"), os.path.join(self.progs, "Fake.lnk")]
        self.assertTrue(all(os.path.getsize(p) > 0 for p in lnk))
        self.assertEqual(sorted(core.installed()["fake"]["shortcuts"]), sorted(lnk))
        same = lambda p: os.path.normcase(os.path.realpath(p))                # 8.3 short names on CI
        self.assertEqual(same(core.shell.read_shortcut(lnk[0])), same(core.exe_path(APP)))
        os.remove(lnk[0])                                                  # the user didn't want it on the desktop
        publish("1.1", make_zip("1.1"))
        core.install(APP, core.latest(APP), shortcuts=True)                # update
        self.assertFalse(os.path.exists(lnk[0]))                           # not pushed back on them
        core.uninstall(APP)
        self.assertFalse(os.path.exists(lnk[1]))

    def test_start_menu_only(self):
        publish("1.0", make_zip("1.0"))
        core.install(APP, core.latest(APP), shortcuts=False)
        self.assertEqual(os.listdir(self.desk), [])
        self.assertEqual(os.listdir(self.progs), ["Fake.lnk"])

    def test_icons_for_everything_already_installed(self):
        publish("1.0", make_zip("1.0"))
        core.install(APP, core.latest(APP))                                # installed by Dock 1.1: no shortcuts
        self.assertEqual(core.ensure_shortcuts([APP], True), 1)
        self.assertEqual(sorted(os.listdir(self.desk) + os.listdir(self.progs)), ["Fake.lnk", "Fake.lnk"])
        self.assertEqual(core.ensure_shortcuts([APP], True), 0)            # nothing missing now

    def test_never_deletes_outside_shortcut_folders(self):
        victim = os.path.join(tempfile.mkdtemp(), "important.lnk"); open(victim, "w").close()
        other = os.path.join(self.desk, "notes.txt"); open(other, "w").close()
        core.shell.remove_shortcuts([victim, other, os.path.join(self.desk, "..", "x.lnk")])
        self.assertTrue(os.path.exists(victim) and os.path.exists(other))

    def test_remove_dock_cleans_everything(self):
        publish("1.0", make_zip("1.0"))
        core.install(APP, core.latest(APP), shortcuts=True)
        calls = []
        saved = (core.set_autostart, core.shell.unregister_uninstall, core.shell.delete_later)
        core.set_autostart = lambda on: calls.append(("autostart", on))   # the real registry stays untouched
        core.shell.unregister_uninstall = lambda: calls.append("apps-entry")
        core.shell.delete_later = lambda paths: calls.append(("delete", paths))
        try:
            dock_lnk = os.path.join(self.desk, "Dock.lnk"); open(dock_lnk, "w").close()
            core.remove_dock([APP])
        finally:
            core.set_autostart, core.shell.unregister_uninstall, core.shell.delete_later = saved
        self.assertFalse(os.path.exists(core.app_dir("fake")))
        self.assertEqual(os.listdir(self.desk) + os.listdir(self.progs), [])
        self.assertIn(("autostart", False), calls); self.assertIn("apps-entry", calls)
        self.assertIn(("delete", [core.DATA]), calls)                      # from source: no Programs\\Dock to remove

    def test_remove_dock_also_removes_apps_unknown_to_catalog(self):
        publish("1.0", make_zip("1.0"))
        core.install(APP, core.latest(APP), shortcuts=False)
        saved = (core.set_autostart, core.shell.unregister_uninstall, core.shell.delete_later)
        core.set_autostart = lambda on: None; core.shell.unregister_uninstall = lambda: None
        core.shell.delete_later = lambda paths: None
        try:
            core.remove_dock([])                                           # e.g. Settings → Apps, catalog not loaded
        finally:
            core.set_autostart, core.shell.unregister_uninstall, core.shell.delete_later = saved
        self.assertEqual(core.installed(), {})
        self.assertEqual(os.listdir(self.progs), [])

    def test_delete_later_really_deletes_odd_paths(self):
        base = tempfile.mkdtemp(prefix="dock del & 100% ")                # spaces, & and % in the name
        a, b = os.path.join(base, "Programs Dock"), os.path.join(base, "data")
        for d in (a, b):
            os.makedirs(os.path.join(d, "sub")); open(os.path.join(d, "sub", "f.txt"), "w").close()
        held = open(os.path.join(a, "sub", "f.txt"))                     # "Dock is still running" for a moment
        core.shell.delete_later([a, b])
        time.sleep(2.5); held.close()
        t = time.time()
        while (os.path.exists(a) or os.path.exists(b)) and time.time() - t < 20:
            time.sleep(0.3)
        self.assertFalse(os.path.exists(a) or os.path.exists(b))
        self.assertTrue(os.path.isdir(base))                               # nothing beyond what was asked

    def test_damaged_record_never_becomes_a_path(self):
        core.write_json(core.STATE, {"..\\..\\x": {"version": "1"}})
        saved = (core.set_autostart, core.shell.unregister_uninstall, core.shell.delete_later)
        core.set_autostart = lambda on: None; core.shell.unregister_uninstall = lambda: None
        core.shell.delete_later = lambda paths: None
        try:
            core.remove_dock([])
        finally:
            core.set_autostart, core.shell.unregister_uninstall, core.shell.delete_later = saved

    def test_bad_names_become_safe_file_names(self):
        self.assertEqual(core.shell.safe_name('Evil\\..\\..\\x:"?'), "Evil....x")
        self.assertEqual(core.shell.safe_name("..."), "app")


class Setup(unittest.TestCase):
    """DockSetup.exe's logic with a tiny payload instead of the real Dock."""
    def setUp(self):
        import setup
        self.setup = setup
        setup.dock_running = lambda: False                                 # never touch a real running Dock
        root = tempfile.mkdtemp(prefix="dock-setup-")
        self.dest = os.path.join(root, "Programs", "Dock")
        self.desk, self.progs = os.path.join(root, "Desktop"), os.path.join(root, "StartMenu")
        core.shell.override.update(desktop=self.desk, programs=self.progs)
        self.payload = os.path.join(root, "Dock.zip")
        self.make("1.2")

    def tearDown(self):
        core.shell.override.clear()

    def make(self, version, evil=False):
        with zipfile.ZipFile(self.payload, "w") as z:
            z.write(os.path.join(PY, "python.exe"), "Dock.exe")
            z.writestr("VERSION", version); z.writestr("_internal/lib.txt", version)
            if evil:
                z.writestr("../../evil.txt", "x")

    def test_install_gives_shortcuts_and_reinstall_replaces(self):
        steps = []
        exe, note = self.setup.install(self.payload, self.dest, lambda f, m: steps.append(f), register=False)
        self.assertEqual(note, "")
        self.assertTrue(os.path.isfile(exe))
        self.assertTrue(os.path.isfile(os.path.join(self.desk, "Dock.lnk")))
        self.assertTrue(os.path.isfile(os.path.join(self.progs, "Dock.lnk")))
        self.assertEqual(steps[-1], 1.0)
        self.make("1.3")
        self.setup.install(self.payload, self.dest, register=False)        # update over the old one
        with open(os.path.join(self.dest, "_internal", "lib.txt")) as f:
            self.assertEqual(f.read(), "1.3")
        self.assertFalse(os.path.exists(self.dest + ".old") or os.path.exists(self.dest + ".new"))

    def test_broken_payload_keeps_installed_dock(self):
        self.setup.install(self.payload, self.dest, register=False)
        self.make("1.3", evil=True)
        with self.assertRaises(self.setup.SetupError):
            self.setup.install(self.payload, self.dest, register=False)
        with open(os.path.join(self.dest, "_internal", "lib.txt")) as f:
            self.assertEqual(f.read(), "1.2")                              # still the working version

    def test_old_installer_never_downgrades(self):
        self.make("1.3"); self.setup.install(self.payload, self.dest, register=False)
        self.make("1.2")
        with self.assertRaisesRegex(self.setup.SetupError, "уже стоит Dock 1.3"):
            self.setup.install(self.payload, self.dest, register=False)
        self.make("1.3"); self.setup.install(self.payload, self.dest, register=False)   # same version: repair is fine

    def test_shortcut_failure_does_not_fail_install(self):
        real = core.shell.make_shortcuts
        core.shell.make_shortcuts = lambda links: (_ for _ in ()).throw(core.shell.ShellError("нет доступа"))
        try:
            exe, note = self.setup.install(self.payload, self.dest, register=False)
        finally:
            core.shell.make_shortcuts = real
        self.assertTrue(os.path.isfile(exe))
        self.assertIn("ярлык не создался", note)

    def test_version_read_from_payload(self):
        self.assertEqual(self.setup.payload_version(self.payload), "1.2")


if __name__ == "__main__":
    unittest.main(verbosity=2)
