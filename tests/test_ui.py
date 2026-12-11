"""Window behaviour, rendered offscreen (no windows on screen, no network). Run: python tests/test_ui.py"""
import os
import sys
import tempfile
import time
import unittest

os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(prefix="dock-ui-")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
import http.server  # noqa: E402
import threading  # noqa: E402


class Down(http.server.BaseHTTPRequestHandler):             # "GitHub is down": answers 503 at once
    def do_GET(self):  # noqa: N802
        self.send_response(503); self.send_header("Content-Length", "0"); self.end_headers()

    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Down)
threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ["DOCK_API"] = f"http://127.0.0.1:{srv.server_port}/api"
os.environ["DOCK_CATALOG"] = f"http://127.0.0.1:{srv.server_port}/catalog.json"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from PySide6.QtWidgets import QApplication, QSystemTrayIcon  # noqa: E402

import app as dock  # noqa: E402
import core  # noqa: E402

core.cache_image = lambda url: None                       # no pictures from the internet in tests

qapp = QApplication(sys.argv)
quits = []
QApplication.quit = staticmethod(lambda: quits.append(1))  # don't end the test run
dock.hard_exit = lambda: quits.append("hard")


def spin(sec):
    t = time.time()
    while time.time() - t < sec:
        qapp.processEvents(); time.sleep(0.02)


class Tray(unittest.TestCase):
    def setUp(self):
        quits.clear(); core.rate_reset = 0
        self.real = QSystemTrayIcon.isSystemTrayAvailable
        QSystemTrayIcon.isSystemTrayAvailable = staticmethod(lambda: True)
        self.w = dock.Main(); self.w.show(); spin(0.3)

    def tearDown(self):
        QSystemTrayIcon.isSystemTrayAvailable = self.real
        self.w.quitting = True; self.w.close()

    def test_close_hides_to_tray(self):
        self.w.close(); spin(0.1)
        self.assertTrue(self.w.isHidden())
        self.assertFalse(quits)                                   # still alive in the tray

    def test_windows_logoff_is_never_blocked(self):
        self.w.end_session()                                      # what commitDataRequest triggers
        self.w.close(); spin(0.1)
        self.assertTrue(quits)                                    # closed for real, not hidden

    def test_logoff_does_not_wait_for_slow_network(self):
        import threading as th
        gate = th.Event()
        self.w.load_job = dock.Job(self.w, lambda j: gate.wait(30))   # a request hanging for 30 s
        self.w.load_job.start()
        self.w.end_session(); t = time.time(); self.w.close()
        self.assertLess(time.time() - t, 3)                       # Windows is not kept waiting
        self.assertIn("hard", quits)                              # a live thread is never destroyed: exit at once
        gate.set(); self.w.load_job.wait()

    def test_permanent_error_does_not_eat_retries(self):
        while self.w.load_job:
            spin(0.05)
        apps = self.w.apps; fresh = {a["id"]: {"version": "1.0", "fresh": True, "size": 1, "url": "", "sha256": "", "notes": "", "date": ""} for a in apps}

        def loaded(errors):
            self.w.load_job = dock.Job(self.w, lambda j: None); self.w.load_job.start(); self.w.load_job.wait()
            self.w._loaded((apps, True, {k: v for k, v in fresh.items() if k not in errors}, errors))

        self.w.retry.stop(); self.w.retry_step = 0
        loaded({"zone": core.DockError("у репозитория нет релиза")})
        self.assertFalse(self.w.retry.isActive())                 # a missing release is not fixed by waiting
        loaded({"zone": core.Offline("нет интернета")})
        self.assertTrue(self.w.retry.isActive())

    def test_rate_limit_waits_for_reset(self):
        while self.w.load_job:
            spin(0.05)
        core.rate_reset = time.time() + 40 * 60                   # GitHub: come back in 40 minutes
        self.w.load_job = dock.Job(self.w, lambda j: None); self.w.load_job.start(); self.w.load_job.wait()
        self.w._loaded((self.w.apps, True, {}, {}))
        self.assertIn("подождать", self.w.status.text())
        self.assertGreater(self.w.retry.remainingTime(), 39 * 60 * 1000)   # not in 2 minutes

    def test_no_background_retry_when_turned_off(self):
        while self.w.load_job:
            spin(0.05)
        self.w.cfg["auto_check"] = False
        self.w._retry_load()
        self.assertIsNone(self.w.load_job)                        # the user said no background network
        self.w.cfg["auto_check"] = True

    def test_installer_quit_message_closes_fast(self):
        import threading as th
        gate = th.Event()
        self.w.load_job = dock.Job(self.w, lambda j: gate.wait(30)); self.w.load_job.start()
        t = time.time(); self.w.message(b"quit")
        self.assertLess(time.time() - t, 3)                       # DockSetup waits 20 s at most
        self.assertTrue(quits)
        gate.set(); self.w.load_job.wait()

    def test_show_message_brings_window(self):
        self.w.hide(); self.w.message(b"show"); spin(0.1)
        self.assertTrue(self.w.isVisible())

    def test_quit_from_tray(self):
        self.w.quit_app(); spin(0.1)
        self.assertTrue(quits)

    def test_offline_schedules_retry(self):
        t = time.time()
        while self.w.load_job and time.time() - t < 20:
            spin(0.1)
        self.assertTrue(self.w.retry.isActive())                  # network not up yet: try again in 2 min
        self.assertEqual(self.w.retry.remainingTime() // 60000, 1)


class LogonWithoutTray(unittest.TestCase):
    def test_waits_for_tray_then_shows_window(self):
        real = QSystemTrayIcon.isSystemTrayAvailable
        QSystemTrayIcon.isSystemTrayAvailable = staticmethod(lambda: False)
        try:
            w = dock.Main()
            self.assertIsNone(w.tray)
            w.wait_for_tray()
            for _ in range(12):
                w._try_tray()                                     # what the 5-second timer does
            self.assertFalse(w.isHidden())                        # no tray after a minute: window instead
            self.assertFalse(w.tray_wait.isActive())
            w.quitting = True; w.close()
        finally:
            QSystemTrayIcon.isSystemTrayAvailable = real


if __name__ == "__main__":
    unittest.main(verbosity=2)
