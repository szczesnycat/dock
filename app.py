"""Dock — the hub's own launcher: store, library, verified installs and updates for Tide, Pulse, Zone and more.

Made by The_Histi
"""
import logging
import os
import sys
import time
import webbrowser

from PySide6.QtCore import QObject, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QMenu, QSystemTrayIcon, QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMainWindow, QMessageBox, QProgressBar, QPushButton, QScrollArea,
                               QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

import core

log = core.log


def hard_exit():
    logging.shutdown(); os._exit(0)

HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))

QSS = """
* { font-family: 'Segoe UI'; color: #e7ebf0; }
QMainWindow, #root { background: #0f1216; }
#top { background: #0b0d10; border-bottom: 1px solid #1c2128; }
#logo { font-size: 19px; font-weight: 700; }
#tab { background: transparent; border: none; padding: 8px 14px; font-size: 14px; font-weight: 600; color: #8a95a3; }
#tab:hover { color: #e7ebf0; }
#tab:checked { color: #e7ebf0; border-bottom: 2px solid #4aa3ff; }
#status { color: #6d7886; font-size: 12px; }
QListWidget#lib { background: #0b0d10; border: none; border-right: 1px solid #1c2128; outline: none; padding: 8px 6px; }
QListWidget#lib::item { padding: 8px 10px; border-radius: 8px; margin: 1px 0; color: #b8c1cc; }
QListWidget#lib::item:hover { background: #161b21; }
QListWidget#lib::item:selected { background: #1b222b; color: #ffffff; }
#h1 { font-size: 30px; font-weight: 700; }
#h2 { font-size: 15px; font-weight: 700; }
#muted { color: #8a95a3; }
#small { color: #6d7886; font-size: 12px; }
#card { background: #151a20; border: 1px solid #1f262e; border-radius: 12px; }
#card:hover { border-color: #2c3642; }
#bigbtn { border: none; border-radius: 8px; padding: 11px 30px; font-size: 15px; font-weight: 700;
          background: #4aa3ff; color: #06101c; }
#bigbtn:disabled { background: #232a33; color: #6d7886; }
#cardbtn { border: none; border-radius: 7px; padding: 7px 18px; font-size: 13px; font-weight: 700; color: #06101c; }
#cardbtn:disabled { background: #232a33; color: #8a95a3; }
#shield { color: #3ecf8e; font-size: 12px; }
#shield:hover { text-decoration: underline; }
#ghost { background: #1b222b; border: 1px solid #27303a; border-radius: 8px; padding: 8px 14px; color: #c9d1db; }
#ghost:hover { background: #222a35; }
#danger { background: transparent; border: 1px solid #3a2328; border-radius: 8px; padding: 8px 14px; color: #ff8a8a; }
#danger:hover { background: #2a1a1e; }
#stat { color: #e7ebf0; font-size: 15px; font-weight: 600; }
#statlbl { color: #6d7886; font-size: 11px; }
#badge { border-radius: 9px; padding: 2px 9px; font-size: 11px; font-weight: 700; background: #1f2a22; color: #3ecf8e; }
#badgeup { border-radius: 9px; padding: 2px 9px; font-size: 11px; font-weight: 700; background: #2b2615; color: #f2c14e; }
QCheckBox { spacing: 10px; font-size: 14px; }
QCheckBox::indicator { width: 18px; height: 18px; border-radius: 5px; border: 1px solid #3a4552; background: #151a20; }
QCheckBox::indicator:checked { background: #4aa3ff; border-color: #4aa3ff; image: url(CHECK_SVG); }
QCheckBox:disabled { color: #6d7886; }
QMenu { background: #151a20; border: 1px solid #27303a; padding: 6px; }
QMenu::item { padding: 6px 22px 6px 14px; border-radius: 5px; color: #e7ebf0; }
QMenu::item:selected { background: #222a35; }
QMenu::item:disabled { color: #6d7886; }
QMenu::separator { height: 1px; background: #27303a; margin: 5px 8px; }
QLabel#welcome { background: #10261c; border: 1px solid #1f5a3d; border-radius: 10px; padding: 12px 16px;
                 color: #b8f0d2; font-size: 14px; }
QProgressBar { background: #1b222b; border: none; border-radius: 4px; height: 8px; }
QProgressBar::chunk { background: #4aa3ff; border-radius: 4px; }
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: #2a323c; border-radius: 4px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
"""


QSS = QSS.replace("CHECK_SVG", os.path.join(HERE, "check.svg").replace("\\", "/"))


def label(text="", obj=None, wrap=False):
    w = QLabel(text)
    if obj:
        w.setObjectName(obj)
    w.setWordWrap(wrap)
    return w


def human_size(n):
    return f"{n / 2**20:.0f} МБ" if n else "—"


def human_time(sec):
    sec = int(sec or 0)
    if sec < 60:
        return "меньше минуты" if sec else "ещё не запускал"
    if sec < 3600:
        return f"{sec // 60} мин"
    return f"{sec / 3600:.1f} ч".replace(".0 ", " ")


def ago(ts):
    if not ts:
        return "никогда"
    d = time.time() - ts
    if d < 120:
        return "только что"
    if d < 3600:
        return f"{int(d // 60)} мин назад"
    if d < 86400:
        return f"{int(d // 3600)} ч назад"
    return time.strftime("%d.%m.%Y", time.localtime(ts))


# =========================================================================== background jobs
class Job(QThread):
    """Runs fn in a thread; result/error come back as signals on the GUI thread."""
    ok = Signal(object)
    fail = Signal(str)
    progress = Signal(int, int)

    def __init__(self, parent, fn):
        super().__init__(parent); self.fn = fn; self.cancel = False

    def run(self):
        try:
            self.ok.emit(self.fn(self))
        except core.DockError as e:
            self.fail.emit(str(e))
        except Exception as e:  # noqa: BLE001
            core.log.exception("job: %s", e)
            self.fail.emit("что-то пошло не так, подробности в dock.log")


class Images(QObject):
    """Downloads pictures one by one in the background and tells who asked."""
    ready = Signal(str, str)                          # url, local path

    def __init__(self, parent):
        super().__init__(parent)
        self.queue, self.done, self.job, self.failed = [], {}, None, set()

    def get(self, url):
        if url in self.done:
            return self.done[url]
        if url not in self.queue and url not in self.failed:
            self.queue.append(url)
        self._next()
        return None

    def _next(self):
        if self.job or not self.queue:
            return
        url = self.queue.pop(0)
        self.job = Job(self, lambda j: core.cache_image(url))
        self.job.ok.connect(lambda p, u=url: self._got(u, p))
        self.job.fail.connect(lambda _e, u=url: self._got(u, None))
        self.job.start()

    def _got(self, url, path):
        self.job.wait(); self.job = None
        if path:
            self.done[url] = path
            self.ready.emit(url, path)
        else:
            self.failed.add(url)                      # tried this round; load() clears it for a retry
        self._next()


# =========================================================================== widgets
class Banner(QWidget):
    """Wide picture with a dark fade at the bottom, like a store header."""
    def __init__(self, height=260, radius=0, dim=0, fit=False):
        super().__init__()
        self.pix = None; self.accent = QColor("#4aa3ff"); self.r = radius; self.dim = dim; self.fit = fit
        self.setFixedHeight(height); self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set(self, path, accent):
        self.pix = QPixmap(path) if path else None
        self.accent = QColor(accent); self.update()

    def paintEvent(self, _e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
        clip = QPainterPath(); clip.addRoundedRect(self.rect(), self.r, self.r); p.setClipPath(clip)
        if self.fit:                                      # card preview: the whole screenshot on a tinted backdrop
            g = QLinearGradient(0, 0, self.width(), self.height())
            c = QColor(self.accent); c.setAlpha(70)
            g.setColorAt(0, c); g.setColorAt(1, QColor("#10141a")); p.fillRect(self.rect(), g)
            if self.pix and not self.pix.isNull():
                box = self.rect().adjusted(14, 12, -14, -12)
                s = self.pix.scaled(box.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
                x = box.x() + (box.width() - s.width()) // 2; y = box.y() + (box.height() - s.height()) // 2
                inner = QPainterPath(); inner.addRoundedRect(x, y, s.width(), s.height(), 6, 6)
                p.save(); p.setClipPath(inner); p.drawPixmap(x, y, s); p.restore()
            return
        if self.pix and not self.pix.isNull():
            s = self.pix.scaled(self.size(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawPixmap((self.width() - s.width()) // 2, 0, s)
            if self.dim:                                  # hero: picture as a backdrop, not as content
                tint = QColor(self.accent); tint.setAlpha(40); p.fillRect(self.rect(), tint)
                p.fillRect(self.rect(), QColor(15, 18, 22, self.dim))
        else:
            g = QLinearGradient(0, 0, self.width(), self.height())
            c = QColor(self.accent); c.setAlpha(90)
            g.setColorAt(0, c); g.setColorAt(1, QColor("#0f1216")); p.fillRect(self.rect(), g)
        fade = QLinearGradient(0, self.height() * 0.35, 0, self.height())
        fade.setColorAt(0, QColor(15, 18, 22, 0)); fade.setColorAt(1, QColor(15, 18, 22, 255))
        p.fillRect(self.rect(), fade)


class StoreCard(QFrame):
    clicked = Signal(str)
    action = Signal(str)

    def __init__(self, app):
        super().__init__(objectName="card"); self.app = app
        self.setCursor(Qt.PointingHandCursor); self.setFixedWidth(300)
        v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 14); v.setSpacing(6)
        self.banner = Banner(169, 12, fit=True); self.banner.set(None, app.get("accent", "#4aa3ff")); v.addWidget(self.banner)
        head = QHBoxLayout(); head.setContentsMargins(16, 4, 16, 0)
        head.addWidget(label(app["name"], "h2")); head.addStretch()
        self.badge = label("", "badge"); self.badge.hide(); head.addWidget(self.badge)
        v.addLayout(head)
        t = label(app.get("tagline", ""), "muted", wrap=True); t.setContentsMargins(16, 0, 16, 0)
        t.setMinimumHeight(36); v.addWidget(t)
        row = QHBoxLayout(); row.setContentsMargins(16, 4, 16, 0)
        self.btn = QPushButton(objectName="cardbtn"); self.btn.setCursor(Qt.PointingHandCursor)
        self.btn.setStyleSheet(f"#cardbtn:enabled {{ background: {app.get('accent', '#4aa3ff')}; }}")
        self.btn.clicked.connect(lambda: self.action.emit(self.app["id"])); row.addWidget(self.btn)
        prog_box = QVBoxLayout(); prog_box.setSpacing(3)
        self.prog = QProgressBar(); self.prog.setTextVisible(False); self.prog.setFixedHeight(8); self.prog.hide()
        self.prog.setStyleSheet(f"QProgressBar::chunk {{ background: {app.get('accent', '#4aa3ff')}; }}")
        self.pct = label("", "small"); self.pct.hide()
        prog_box.addWidget(self.prog); prog_box.addWidget(self.pct)
        row.addSpacing(10); row.addLayout(prog_box, 1)
        v.addLayout(row)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self.app["id"])


# =========================================================================== app page
class AppPage(QScrollArea):
    def __init__(self, main):
        super().__init__(); self.main = main; self.app = None
        self.setWidgetResizable(True); self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget(); body.setObjectName("root"); self.setWidget(body)
        v = QVBoxLayout(body); v.setContentsMargins(0, 0, 0, 30); v.setSpacing(0)
        self.banner = Banner(220, dim=150); v.addWidget(self.banner)
        inner = QVBoxLayout(); inner.setContentsMargins(36, 0, 36, 0); inner.setSpacing(14); v.addLayout(inner)
        self.title = label("", "h1"); inner.addWidget(self.title)
        self.tagline = label("", "muted", wrap=True); inner.addWidget(self.tagline)

        bar = QHBoxLayout(); bar.setSpacing(18)
        self.big = QPushButton(objectName="bigbtn"); self.big.setCursor(Qt.PointingHandCursor)
        self.big.clicked.connect(self._big); bar.addWidget(self.big)
        self.stats = {}
        for key, name in (("ver", "ВЕРСИЯ"), ("size", "РАЗМЕР"), ("last", "ПОСЛЕДНИЙ ЗАПУСК"), ("played", "ВРЕМЯ В ПРОГРАММЕ")):
            box = QVBoxLayout(); box.setSpacing(0)
            box.addWidget(label(name, "statlbl")); self.stats[key] = label("—", "stat"); box.addWidget(self.stats[key])
            bar.addLayout(box)
        bar.addStretch()
        self.cancel = QPushButton("Отмена", objectName="ghost"); self.cancel.clicked.connect(main.cancel_install)
        bar.addWidget(self.cancel)
        inner.addLayout(bar)
        self.prog = QProgressBar(); self.prog.setTextVisible(False); self.prog.setFixedHeight(8); inner.addWidget(self.prog)
        self.prog_text = label("", "small"); inner.addWidget(self.prog_text)
        self.msg = label("", "muted", wrap=True); inner.addWidget(self.msg)
        self.shield = label("", "shield"); self.shield.setTextFormat(Qt.RichText)
        self.shield.linkActivated.connect(lambda _u: self._show_hash()); inner.addWidget(self.shield)

        self.about = label("", None, wrap=True); self.about.setStyleSheet("font-size: 14px; line-height: 140%;")
        inner.addWidget(self.about)
        self.shots = QHBoxLayout(); self.shots.setSpacing(12); inner.addLayout(self.shots)

        inner.addSpacing(6); inner.addWidget(label("Что нового", "h2"))
        self.notes = QLabel(); self.notes.setTextFormat(Qt.MarkdownText); self.notes.setWordWrap(True)
        self.notes.setObjectName("muted"); self.notes.setOpenExternalLinks(False)
        self.notes.linkActivated.connect(lambda u: u.startswith("https://") and webbrowser.open(u)); inner.addWidget(self.notes)

        tools = QHBoxLayout(); tools.setSpacing(8)
        self.b_folder = QPushButton("Открыть папку", objectName="ghost"); self.b_folder.clicked.connect(
            lambda: core.open_folder(core.app_dir(self.app["id"])))
        self.b_git = QPushButton("Исходный код на GitHub", objectName="ghost"); self.b_git.clicked.connect(
            lambda: webbrowser.open("https://github.com/" + self.app["repo"]))
        self.b_del = QPushButton("Удалить", objectName="danger"); self.b_del.clicked.connect(self._uninstall)
        for b in (self.b_folder, self.b_git, self.b_del):
            b.setCursor(Qt.PointingHandCursor); tools.addWidget(b)
        tools.addStretch(); inner.addSpacing(8); inner.addLayout(tools)
        self.hint = label("Каждая загрузка сверяется с контрольной суммой SHA-256 от GitHub. Программа ставится в "
                          "твою папку пользователя — права админа не нужны.", "small", wrap=True)
        inner.addWidget(self.hint)
        inner.addStretch()

    def show_app(self, app):
        same = self.app and self.app["id"] == app["id"]
        self.app = app
        if not same:
            self.verticalScrollBar().setValue(0); self.msg.setText("")
        imgs = app.get("images") or []
        self.banner.set(self.main.images.get(imgs[0]) if imgs else None, app.get("accent", "#4aa3ff"))
        self.title.setText(app["name"]); self.tagline.setText(app.get("tagline", ""))
        self.about.setText(app.get("about", ""))
        while self.shots.count():
            w = self.shots.takeAt(0).widget()
            if w:
                w.hide(); w.setParent(None); w.deleteLater()
        for url in imgs[:3]:
            b = Banner(141, 10, fit=True); b.setFixedWidth(250); b.set(self.main.images.get(url), app.get("accent", "#4aa3ff"))
            self.shots.addWidget(b)
        self.shots.addStretch()
        self.refresh()

    def refresh(self):
        app = self.app
        if not app:
            return
        m = self.main
        rel = m.releases.get(app["id"])
        inst = m.inst().get(app["id"])
        busy = m.installing == app["id"]
        accent = app.get("accent", "#4aa3ff")
        self.big.setStyleSheet(f"#bigbtn:enabled {{ background: {accent}; }}")
        self.prog.setStyleSheet(f"QProgressBar::chunk {{ background: {accent}; }}")
        up = bool(inst and rel and core.newer(rel["version"], inst["version"]))
        is_running = app["id"] in m.running
        if busy:
            self.big.setText("Удаляю…" if getattr(m.job, "uninstalling", False) else "Загружаю…"); self.big.setEnabled(False)
        elif is_running:
            self.big.setText("Запущено"); self.big.setEnabled(False)
        elif up:
            self.big.setText(f"Обновить до {rel['version']}"); self.big.setEnabled(m.installing is None)
        elif inst:
            self.big.setText("Запустить"); self.big.setEnabled(True)
        else:
            again = app["id"] in core.installed()         # on record, but the exe is gone
            self.big.setText("Установить заново" if again else "Установить")
            self.big.setEnabled(bool(rel) and m.installing is None)
            if again and not busy:
                self.msg.setText(f"Файлы {app['name']} пропали (удалил антивирус или кто-то вручную). "
                                 "Можно установить заново — настройки программы не потеряются.")
            if not rel:
                self.big.setText("Нет связи с GitHub" if m.loaded else "Проверяю…")
        self.cancel.setVisible(busy); self.prog.setVisible(busy); self.prog_text.setVisible(busy)
        self.msg.setVisible(bool(self.msg.text()))       # no empty gap above the ✓ line
        self.stats["ver"].setText(inst["version"] if inst else (rel["version"] if rel else "—"))
        self.stats["size"].setText(human_size(rel["size"]) if rel else "—")
        self.stats["last"].setText(ago(inst.get("last_run")) if inst else "—")
        self.stats["played"].setText(human_time(inst.get("played")) if inst else "—")
        self.notes.setText((f"**{rel['version']}** · {rel['date']}\n\n" + rel["notes"]) if rel else
                           "Загружу, когда будет связь с GitHub.")
        self.b_folder.setVisible(bool(inst)); self.b_del.setVisible(bool(inst) and not busy)
        self.b_del.setEnabled(not is_running)
        self.shield.setVisible(bool(inst and inst.get("sha256")))
        if inst and inst.get("sha256"):
            self.shield.setText(f"✓ Проверено: SHA-256 совпал с GitHub · <code>{inst['sha256'][:12]}…</code> · "
                                f"<a href='#' style='color:#3ecf8e'>показать полностью</a>")

    def _show_hash(self):
        inst = core.installed().get(self.app["id"], {})
        box = QMessageBox(self); box.setWindowTitle("Контрольная сумма")
        box.setText(f"{self.app['name']} {inst.get('version', '')}\n\nSHA-256 архива, который скачал Dock:\n"
                    f"{inst.get('sha256', '')}\n\nОн совпал с суммой, которую GitHub публикует для этого релиза. "
                    "Можешь сравнить сам на странице релиза.")
        box.setTextInteractionFlags(Qt.TextSelectableByMouse); box.exec()

    def set_progress(self, done, total, speed=0.0):
        if total:
            self.prog.setRange(0, total); self.prog.setValue(done)
        else:
            self.prog.setRange(0, 0)
        text = f"{done / 2**20:.0f} из {total / 2**20:.0f} МБ" if total else f"{done / 2**20:.0f} МБ"
        if speed > 0:
            text += f" · {speed / 2**20:.1f} МБ/с"
            if total and done < total:
                left = (total - done) / speed
                text += f" · осталось {int(left)} с" if left < 90 else f" · осталось {int(left // 60)} мин"
        self.prog_text.setText(text)

    def _big(self):
        app = self.app
        rel = self.main.releases.get(app["id"])
        inst = self.main.inst().get(app["id"])
        if inst and not (rel and core.newer(rel["version"], inst["version"])):
            self.main.launch(app)
        else:
            self.main.install(app)

    def _uninstall(self):
        r = QMessageBox.question(self, "Удалить", f"Удалить {self.app['name']}? Настройки программы "
                                 "в её собственной папке данных останутся.")
        if r == QMessageBox.Yes:
            self.main.uninstall(self.app)


# =========================================================================== main window
class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Dock"); self.resize(1120, 720); self.setMinimumSize(900, 600)
        ico = os.path.join(HERE, "dock.ico")
        if os.path.exists(ico):
            self.setWindowIcon(QIcon(ico))
        self.apps, self.releases, self.errors = [], {}, {}
        self.loaded = False; self.online = False
        self.installing = None; self.job = None; self.load_job = None; self.queue = []; self.scan_job = None
        self.running = set(); self.run_seen = {}
        self.scan_every = 3.0; self.ending = False
        self.cfg = core.settings(); self.quitting = False; self.dock_rel = None; self.tray_tries = 0; self.wipe = []; self.self_check = False; self.dl_speed = (0, 0, 0.0); self.tray = None
        self.images = Images(self); self.images.ready.connect(lambda *_: self._images_arrived())
        self.icons = {}

        root = QWidget(objectName="root"); self.setCentralWidget(root)
        v = QVBoxLayout(root); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(0)
        top = QFrame(objectName="top"); top.setFixedHeight(56); v.addWidget(top)
        th = QHBoxLayout(top); th.setContentsMargins(20, 0, 20, 0); th.setSpacing(6)
        mark = QLabel(); mark.setPixmap(QIcon(os.path.join(HERE, "dock.ico")).pixmap(32, 32))
        th.addWidget(mark); th.addSpacing(6)
        th.addWidget(label("Dock", "logo")); th.addSpacing(24)
        self.tabs = QButtonGroup(self)
        for i, name in enumerate(("Магазин", "Библиотека", "Настройки")):
            b = QPushButton(name, objectName="tab"); b.setCheckable(True); b.setCursor(Qt.PointingHandCursor)
            self.tabs.addButton(b, i); th.addWidget(b)
        th.addStretch()
        self.status = label("", "status"); th.addWidget(self.status)
        self.b_self = QPushButton(objectName="ghost"); self.b_self.hide(); th.addWidget(self.b_self)
        self.b_self.clicked.connect(lambda: webbrowser.open("https://github.com/szczesnycat/dock/releases/latest"))
        self.b_reload = QPushButton("Проверить обновления", objectName="ghost"); self.b_reload.clicked.connect(self.manual_check)
        th.addWidget(self.b_reload)

        self.stack = QStackedWidget(); v.addWidget(self.stack, 1)
        # store
        store = QScrollArea(); store.setWidgetResizable(True)
        sbody = QWidget(objectName="root"); store.setWidget(sbody)
        sv = QVBoxLayout(sbody); sv.setContentsMargins(36, 28, 36, 28); sv.setSpacing(6)
        sv.addWidget(label("Программы хаба", "h1"))
        sv.addWidget(label("Маленькие честные программы для Windows: без рекламы, с открытым кодом. "
                           "Ставятся и обновляются в один клик.", "muted", wrap=True))
        sv.addSpacing(10)
        self.welcome = label("✓ Dock установлен. Ярлык — на рабочем столе и в «Пуске». Нажми «Установить всё» — "
                             "и у Tide, Pulse и Zone ярлыки появятся там же.", "ok", wrap=True)
        self.welcome.setObjectName("welcome"); self.welcome.hide(); sv.addWidget(self.welcome); sv.addSpacing(4)
        self.b_all = QPushButton("Установить всё", objectName="ghost"); self.b_all.setCursor(Qt.PointingHandCursor)
        self.b_all.clicked.connect(self.install_all); sv.addWidget(self.b_all, 0, Qt.AlignLeft)
        sv.addSpacing(10)
        self.grid = QGridLayout(); self.grid.setSpacing(18); self.grid.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        sv.addLayout(self.grid); sv.addStretch()
        sv.addWidget(label(f"Dock {core.VERSION} · Made by The_Histi", "small"))
        self.stack.addWidget(store)
        # library
        lib = QWidget(); lh = QHBoxLayout(lib); lh.setContentsMargins(0, 0, 0, 0); lh.setSpacing(0)
        self.list = QListWidget(objectName="lib"); self.list.setFixedWidth(230); self.list.setIconSize(QSize(22, 22))
        self.list.currentRowChanged.connect(self._pick)
        side = QWidget(); side.setFixedWidth(230); sl = QVBoxLayout(side); sl.setContentsMargins(0, 0, 0, 0); sl.setSpacing(0)
        sl.addWidget(self.list, 1)
        self.lib_hint = label("Серым — ещё не установлено. Нажми на программу и «Установить».", "small", wrap=True)
        self.lib_hint.setContentsMargins(14, 8, 14, 14)
        self.lib_hint.setStyleSheet("background: #0b0d10; border-right: 1px solid #1c2128;")
        sl.addWidget(self.lib_hint); lh.addWidget(side)
        self.page = AppPage(self); lh.addWidget(self.page, 1)
        self.stack.addWidget(lib)
        self.stack.addWidget(self._settings_page())

        self.tabs.idClicked.connect(self.stack.setCurrentIndex)
        self.cards = {}
        self.load()
        self.tabs.button(1 if self.inst() else 0).setChecked(True)
        self.stack.setCurrentIndex(1 if self.inst() else 0)

        self.watch = QTimer(self, interval=3000, timeout=self._watch_running); self.watch.start()
        self.checker = QTimer(self, interval=core.CHECK_EVERY * 1000, timeout=self._auto_check)
        if self.cfg["auto_check"]:
            self.checker.start()
        self.tray_wait = QTimer(self, interval=5000, timeout=self._try_tray)
        self.retry = QTimer(self, singleShot=True, timeout=self._retry_load); self.retry_step = 0
        core.fix_autostart(self.cfg["autostart"])
        self._make_tray()

    # ------------------------------------------------------------------ settings page
    def _settings_page(self):
        page = QScrollArea(); page.setWidgetResizable(True)
        body = QWidget(objectName="root"); page.setWidget(body)
        v = QVBoxLayout(body); v.setContentsMargins(36, 28, 36, 28); v.setSpacing(14)
        v.addWidget(label("Настройки", "h1"))

        def option(text, hint, checked, slot, enabled=True):
            box = QFrame(objectName="card"); bl = QVBoxLayout(box); bl.setContentsMargins(18, 14, 18, 14); bl.setSpacing(4)
            c = QCheckBox(text); c.setChecked(checked); c.setEnabled(enabled); c.toggled.connect(slot); bl.addWidget(c)
            h = label(hint, "small", wrap=True); h.setContentsMargins(30, 0, 0, 0); bl.addWidget(h)
            v.addWidget(box); return c
        self.c_tray = option("Сворачивать в трей при закрытии окна",
                             "Dock остаётся возле часов и может сказать, когда выйдет обновление. "
                             "Выйти совсем — правой кнопкой по значку → «Выйти».",
                             self.cfg["tray"], lambda x: self._set("tray", x),
                             QSystemTrayIcon.isSystemTrayAvailable())
        self.c_check = option("Проверять обновления в фоне",
                              "Раз в 6 часов спрашивает GitHub, не вышло ли что-то новое, и показывает "
                              "уведомление. Сам ничего не скачивает и не ставит.",
                              self.cfg["auto_check"], self._set_check)
        can = core.autostart_command() is not None
        self.c_auto = option("Запускать вместе с Windows",
                             "Свёрнутым в трей, без окна. Пишется в автозагрузку твоего пользователя, "
                             "права админа не нужны." if can else
                             "Доступно в собранном Dock.exe (сейчас Dock запущен из исходников).",
                             can and core.get_autostart(), self._set_autostart, can)
        self.c_icons = option("Ярлыки новых программ на рабочем столе",
                              "В «Пуске» ярлык появляется всегда, на рабочем столе — если галочка стоит. "
                              "При удалении программы её ярлыки убираются.",
                              self.cfg["desktop_icons"], lambda x: self._set("desktop_icons", x))
        v.addSpacing(6); v.addWidget(label("Где что лежит", "h2"))
        v.addWidget(label("Программы: %LOCALAPPDATA%\\Dock\\apps\n"
                          f"Список программ берётся отсюда: {core.CATALOG_URL}", "muted", wrap=True))
        row = QHBoxLayout(); row.setSpacing(8)
        for text, fn in (("Открыть папку программ", lambda: core.open_folder(core.APPS)),
                         ("Открыть журнал", lambda: core.open_folder(core.DATA)),
                         ("Dock на GitHub", lambda: webbrowser.open("https://github.com/szczesnycat/dock"))):
            b = QPushButton(text, objectName="ghost"); b.setCursor(Qt.PointingHandCursor); b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(); v.addLayout(row)
        v.addSpacing(6); v.addWidget(label("Обслуживание", "h2"))
        row2 = QHBoxLayout(); row2.setSpacing(8)
        b_me = QPushButton("Проверить, нет ли новой версии Dock", objectName="ghost"); b_me.clicked.connect(self._check_self)
        self.b_icons = QPushButton("Ярлыки для всех программ", objectName="ghost"); self.b_icons.clicked.connect(self.make_icons)
        self.b_wipe = QPushButton("Удалить все программы", objectName="danger"); self.b_wipe.clicked.connect(self.uninstall_all)
        self.b_dock = QPushButton("Удалить Dock целиком", objectName="danger"); self.b_dock.clicked.connect(self.remove_dock)
        for b in (b_me, self.b_icons, self.b_wipe, self.b_dock):
            b.setCursor(Qt.PointingHandCursor); row2.addWidget(b)
        row2.addStretch(); v.addLayout(row2)
        self.maint = label("«Удалить Dock целиком» убирает программы, их ярлыки, автозапуск и сам Dock. "
                           "Настройки самих программ остаются. Ещё так можно: Параметры Windows → Приложения → Dock.",
                           "small", wrap=True)
        v.addWidget(self.maint)
        v.addStretch()
        v.addWidget(label(f"Dock {core.VERSION} · Made by The_Histi · MIT", "small"))
        return page

    def make_icons(self):
        if self.installing:
            return
        self.installing = "__icons"; self.maint.setText("Делаю ярлыки…"); self.render()
        desk = self.cfg["desktop_icons"]

        def work(j):
            try:
                return core.ensure_shortcuts(self.apps, desk)
            except core.shell.ShellError as e:
                raise core.DockError(str(e))
        self.job = Job(self, work)

        def done(n, err=None):
            self.job.wait(); self.job = None; self.installing = None
            self.maint.setText(f"Не получилось: {err}" if err else
                               f"Готово: ярлыки добавлены для {n} программ." if n else "Все ярлыки уже на месте.")
            self.render()
        self.job.ok.connect(done); self.job.fail.connect(lambda e: done(0, e))
        self.job.start()

    def remove_dock(self):
        if self.installing:
            return
        names = [a["name"] for a in self.apps if a["id"] in self.inst()]
        what = ("программы " + ", ".join(names) + ", их ярлыки, " if names else "") + "автозапуск и сам Dock"
        if QMessageBox.question(self, "Удалить Dock", f"Удалить {what}?\nНастройки самих программ останутся. "
                                "Вернуть можно, скачав DockSetup.exe заново.") != QMessageBox.Yes:
            return
        self.installing = "__dock"; self.maint.setText("Удаляю…"); self.render()
        self.job = Job(self, lambda j: core.remove_dock(self.apps))

        def done(err):
            self.job.wait(); self.job = None; self.installing = None
            if err:
                self.maint.setText("Не получилось: " + err); self.render(); return
            self.end_session(); self.close()          # exit quickly so the cleanup can take our folder
        self.job.ok.connect(lambda _r: done(None)); self.job.fail.connect(done)
        self.job.start()

    def show_welcome(self):
        self.welcome.show(); self.tabs.button(0).setChecked(True); self.stack.setCurrentIndex(0)

    def message(self, data):
        """Another Dock or DockSetup.exe talking over the local pipe."""
        if data.strip() == b"quit":                   # DockSetup is updating Dock: close fast, like at logoff
            self.end_session(); self.close()
        elif data.strip() == b"show":
            self.bring_up()

    def _check_self(self):
        self.self_check = True; self.manual_check()

    def uninstall_all(self):
        inst = [a for a in self.apps if a["id"] in self.inst()]
        if not inst or self.installing:
            return
        names = ", ".join(a["name"] for a in inst)
        if QMessageBox.question(self, "Удалить всё", f"Удалить {names}? Их настройки останутся.") != QMessageBox.Yes:
            return
        self.wipe = [a["id"] for a in inst]; self._next_wipe()

    def _next_wipe(self):
        if self.wipe and not self.installing:
            a = self._app(self.wipe.pop(0))
            if a:
                self.uninstall(a)

    def _set(self, key, value):
        self.cfg[key] = value; core.save_settings(self.cfg)

    def _set_check(self, on):
        self._set("auto_check", on)
        self.checker.start() if on else self.checker.stop()

    def _set_autostart(self, on):
        if core.set_autostart(on):
            self._set("autostart", on)
        else:
            self.c_auto.blockSignals(True); self.c_auto.setChecked(not on); self.c_auto.blockSignals(False)
            self.status.setText("Не получилось изменить автозагрузку")

    # ------------------------------------------------------------------ tray
    def wait_for_tray(self):
        self.tray_tries = 0; self.tray_wait.start()

    def _try_tray(self):
        self.tray_tries += 1
        self._make_tray()
        if self.tray:
            self.tray_wait.stop()
        elif self.tray_tries >= 12:                   # a minute without a tray: show the window instead
            self.tray_wait.stop(); self.show()

    def _make_tray(self):
        if self.tray or not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(self.windowIcon(), self); self.tray.setToolTip("Dock")
        self.tray_menu = QMenu(); self.tray.setContextMenu(self.tray_menu)
        self.tray_menu.aboutToShow.connect(self._fill_tray_menu); self._fill_tray_menu()
        self.tray.activated.connect(lambda r: r in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick)
                                    and self.bring_up())
        self.tray.messageClicked.connect(lambda: (self.bring_up(), self.tabs.button(0).click()))
        self.tray.show()

    def _fill_tray_menu(self):
        m = self.tray_menu; m.clear()
        m.addAction("Открыть Dock", self.bring_up)
        inst = self.inst()
        apps = [a for a in self.apps if a["id"] in inst]
        if apps:
            m.addSeparator()
            for a in apps:
                act = QAction(("● " if a["id"] in self.running else "") + "Запустить " + a["name"], m)
                act.setEnabled(a["id"] not in self.running)
                act.triggered.connect(lambda _c=False, a=a: self.launch(a)); m.addAction(act)
        pend = self._pending()
        if pend:
            m.addSeparator()
            for k, (n, v) in pend.items():
                if k == "__dock":
                    m.addAction(f"Скачать Dock {v}…", lambda: webbrowser.open(
                        "https://github.com/szczesnycat/dock/releases/latest"))
                else:
                    m.addAction(f"Обновить {n} до {v}", lambda k=k: (self.bring_up(), self.open_app(k)))
        m.addSeparator()
        m.addAction("Проверить обновления", self.manual_check)
        m.addAction("Выйти", self.quit_app)

    def bring_up(self):
        self.showNormal(); self.raise_(); self.activateWindow()
        self.watch.setInterval(3000)

    def _auto_check(self):
        """The 6-hour timer: a fresh round of retries each time."""
        if self.cfg["auto_check"] and not self.installing:
            self.retry_step = 0; self.load()

    def _retry_load(self):
        if self.cfg["auto_check"] and not self.installing:   # background check off: no network on its own
            self.load()

    def manual_check(self):
        self.retry_step = 0; self.load()

    def _pending(self):
        """{id: (name, version)} of everything with a newer version, Dock itself included."""
        out = {a["id"]: (a["name"], self.releases[a["id"]]["version"]) for a in self.apps if self._has_update(a)}
        if self.dock_rel and core.newer(self.dock_rel["version"], core.VERSION):
            out["__dock"] = ("Dock", self.dock_rel["version"])
        return out

    def _notify_updates(self):
        pend = self._pending()
        if self.tray:                                 # always visible, not only in a balloon
            tip = ("Dock — есть обновления: " + ", ".join(f"{n} {v}" for n, v in pend.values())) if pend else "Dock"
            self.tray.setToolTip(tip if len(tip) <= 120 else f"Dock — есть обновления: {len(pend)} шт.")
        new = core.new_updates({k: v for k, (_n, v) in pend.items()}, self.cfg["notified"])
        if new and self.tray and (self.isHidden() or self.isMinimized()):
            names = ", ".join(f"{pend[k][0]} {v}" for k, v in new.items())
            self.tray.showMessage("Dock", f"Вышло обновление: {names}. Нажми, чтобы открыть.",
                                  QSystemTrayIcon.Information, 8000)
            now = int(time.time())
            self.cfg["notified"].update({k: f"{v}|{now}" for k, v in new.items()}); core.save_settings(self.cfg)

    def quit_app(self):
        self.quitting = True
        self.close()                                  # closeEvent quits, or resets quitting if the user said no

    # ------------------------------------------------------------------ data
    def load(self):
        if self.load_job:
            return
        self.status.setText("Проверяю обновления…"); self.b_reload.setEnabled(False)
        self.images.failed.clear()

        def work(_job):
            apps, online = core.catalog()
            rels, errs = {}, {}
            for a in apps:
                try:
                    rels[a["id"]] = core.latest(a)
                except core.DockError as e:
                    errs[a["id"]] = e
            try:                                      # Dock itself
                rels["__dock"] = core.latest({"id": "dock", "repo": "szczesnycat/dock"})
            except core.DockError:
                pass
            core.adopt(apps)                          # here, in the worker: may wait on a busy file
            return apps, online, rels, errs
        self.load_job = Job(self, work)
        self.load_job.ok.connect(self._loaded)
        self.load_job.fail.connect(lambda e: self._loaded(None, e))
        self.load_job.start()
        if not self.apps:
            self.apps = [dict(a) for a in core.BUILTIN["apps"]]
            self._build()

    def _loaded(self, res, err=None):
        self.load_job.wait(); self.load_job = None; self.loaded = True; self.b_reload.setEnabled(True)
        if res:
            apps, self.online, self.releases, self.errors = res
            if [a["id"] for a in apps] != [a["id"] for a in self.apps] or apps != self.apps:
                self.apps = apps; self._build()
        me = self.releases.pop("__dock", None)
        self.b_self.setVisible(bool(me and core.newer(me["version"], core.VERSION)))
        if me:
            self.b_self.setText(f"Вышел Dock {me['version']}")
        if self.self_check:
            self.self_check = False
            self.maint.setText(f"Вышел Dock {me['version']} — кнопка вверху откроет страницу загрузки."
                               if me and core.newer(me["version"], core.VERSION) else
                               f"У тебя последняя версия Dock ({core.VERSION})." if me else
                               "Не получилось спросить GitHub — проверь интернет.")
        ups = [a["name"] for a in self.apps if self._has_update(a)]
        stale = [r for r in self.releases.values() if not r.get("fresh")]
        temporary = [e for e in self.errors.values() if isinstance(e, (core.Offline, core.RateLimited))]
        limited = any(isinstance(e, core.RateLimited) for e in self.errors.values())
        limited = limited or core.rate_limited()
        if limited:
            self.status.setText(("Есть обновления: " + ", ".join(ups) + " · " if ups else "")
                                + "GitHub просит подождать — проверю ещё раз позже")
        elif err or (res and not self.releases):
            self.status.setText("Нет связи — показываю то, что знаю")
        elif stale:
            self.status.setText("Офлайн — показываю данные прошлой проверки")
        elif ups:
            self.status.setText("Есть обновления: " + ", ".join(ups))
        else:
            self.status.setText("Всё свежее · проверено " + time.strftime("%H:%M"))
        # retry only what time can fix: no network, GitHub's rate limit, stale cache. A repo without a release
        # is a permanent error and must not use up the retries.
        failed = bool(err or temporary or [r for r in self.releases.values() if not r.get("fresh")])
        if limited:                                   # retrying before GitHub's reset only burns requests
            self.retry.start(int(max(60, core.rate_reset - time.time() + 30) * 1000))
        elif failed and self.retry_step < 3:          # e.g. right after logon the network isn't up yet
            self.retry.start([2, 5, 15][self.retry_step] * 60 * 1000); self.retry_step += 1
        elif not failed:
            self.retry_step = 0
        self.dock_rel = me
        self.render()
        self._notify_updates()

    def inst(self):
        """Installed apps whose exe is really there."""
        st = core.installed(quick=True)
        return {a["id"]: st[a["id"]] for a in self.apps if a["id"] in st and os.path.isfile(core.exe_path(a))}

    def _has_update(self, app):
        inst = self.inst().get(app["id"]); rel = self.releases.get(app["id"])
        return bool(inst and rel and core.newer(rel["version"], inst["version"]))

    # ------------------------------------------------------------------ building
    def _build(self):
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w:
                w.hide(); w.setParent(None); w.deleteLater()
        self.cards = {}
        for i, a in enumerate(self.apps):
            c = StoreCard(a); c.clicked.connect(self.open_app); c.action.connect(self.card_action)
            self.grid.addWidget(c, i // 3, i % 3); self.cards[a["id"]] = c
            for url in (a.get("images") or [])[:3] + ([a["icon"]] if a.get("icon") else []):
                self.images.get(url)
        cur = self.list.currentRow()
        self.list.blockSignals(True); self.list.clear()
        for a in self.apps:
            it = QListWidgetItem(a["name"]); it.setData(Qt.UserRole, a["id"]); self.list.addItem(it)
        self.list.blockSignals(False)
        self.list.setCurrentRow(max(0, cur))
        self._images_arrived()

    def _images_arrived(self):
        for a in self.apps:
            imgs = a.get("images") or []
            c = self.cards.get(a["id"])
            if c and imgs:
                p = self.images.done.get(imgs[0])
                if p and c.banner.pix is None:
                    c.banner.set(p, a.get("accent", "#4aa3ff"))
        for i in range(self.list.count()):
            it = self.list.item(i); a = self._app(it.data(Qt.UserRole))
            p = a and a.get("icon") and self.images.done.get(a["icon"])
            if p and it.icon().isNull():
                it.setIcon(QIcon(p))
        if self.page.app:
            self.page.show_app(self._app(self.page.app["id"]) or self.page.app)

    def _app(self, app_id):
        return next((a for a in self.apps if a["id"] == app_id), None)

    def render(self):
        inst = self.inst()
        for a in self.apps:
            c = self.cards.get(a["id"])
            if not c:
                continue
            if self._has_update(a):
                c.badge.setObjectName("badgeup"); c.badge.setText("ОБНОВЛЕНИЕ"); c.badge.show()
            elif a["id"] in self.running:
                c.badge.setObjectName("badge"); c.badge.setText("ЗАПУЩЕНО"); c.badge.show()
            elif a["id"] in inst:
                c.badge.setObjectName("badge"); c.badge.setText("УСТАНОВЛЕНО"); c.badge.show()
            else:
                c.badge.hide()
            c.badge.style().unpolish(c.badge); c.badge.style().polish(c.badge)
            rel = self.releases.get(a["id"])
            busy = self.installing == a["id"]; queued = a["id"] in self.queue
            c.prog.setVisible(busy); c.pct.setVisible(busy)
            if not busy:
                c.pct.setText("")
            if busy:
                c.btn.setText("Загружаю…"); c.btn.setEnabled(False)
            elif queued:
                c.btn.setText("В очереди"); c.btn.setEnabled(False)
            elif a["id"] in self.running:
                c.btn.setText("Запущено"); c.btn.setEnabled(False)
            elif self._has_update(a):
                c.btn.setText("Обновить"); c.btn.setEnabled(self.installing is None)
            elif a["id"] in inst:
                c.btn.setText("Запустить"); c.btn.setEnabled(True)
            else:
                c.btn.setText("Установить" if rel else "Проверяю…" if not self.loaded else "Нет связи")
                c.btn.setEnabled(bool(rel) and self.installing is None)
        self.b_wipe.setEnabled(bool(inst) and self.installing is None)
        self.b_icons.setEnabled(bool(inst) and self.installing is None)
        self.b_dock.setEnabled(self.installing is None)
        todo = [a for a in self.apps if self.releases.get(a["id"]) and (a["id"] not in inst or self._has_update(a))]
        self.b_all.setVisible(len(todo) > 1 and self.installing is None)
        self.b_all.setText("Установить и обновить всё" if any(a["id"] in inst for a in todo) else "Установить всё")
        for i in range(self.list.count()):
            it = self.list.item(i); a = self._app(it.data(Qt.UserRole))
            mark = " ●" if a and a["id"] in self.running else (" ↑" if a and self._has_update(a) else "")
            it.setText(a["name"] + mark if a else it.text())
            it.setForeground(QColor("#e7ebf0" if a and a["id"] in inst else "#6d7886"))
        self.lib_hint.setVisible(len(inst) < len(self.apps))
        self.page.refresh()

    # ------------------------------------------------------------------ actions
    def open_app(self, app_id):
        self.tabs.button(1).setChecked(True); self.stack.setCurrentIndex(1)
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == app_id:
                self.list.setCurrentRow(i)

    def _pick(self, row):
        if row < 0:
            return
        a = self._app(self.list.item(row).data(Qt.UserRole))
        if a:
            self.page.show_app(a)

    def card_action(self, app_id):
        a = self._app(app_id)
        if not a:
            return
        if a["id"] in self.inst() and not self._has_update(a):
            self.launch(a)
        else:
            self.install(a)

    def install_all(self):
        inst = self.inst()
        self.queue = [a["id"] for a in self.apps if self.releases.get(a["id"])
                      and (a["id"] not in inst or self._has_update(a))]
        self._next_in_queue()

    def _next_in_queue(self):
        while self.queue and not self.installing:
            a = self._app(self.queue.pop(0))
            if a:
                self.install(a)
        self.render()

    def install(self, app):
        rel = self.releases.get(app["id"])
        if not rel or self.installing:
            return
        self.installing = app["id"]; self.page.msg.setText(""); self.page.set_progress(0, rel.get("size", 0))
        self.dl_speed = (time.time(), 0, 0.0)

        icons = self.cfg["desktop_icons"]
        self.job = Job(self, lambda j: core.install(app, rel, progress=lambda d, t: j.progress.emit(d, t),
                                                    cancelled=lambda: j.cancel, shortcuts=icons))
        self.job.progress.connect(lambda d, t: self._progress(app["id"], d, t))
        self.job.ok.connect(lambda _r: self._installed(app, None))
        self.job.fail.connect(lambda e: self._installed(app, e))
        self.job.start(); self.render()

    def _progress(self, app_id, done, total):
        now = time.time()
        t0, d0, sp = self.dl_speed
        if now - t0 >= 0.7:                           # smoothed speed, refreshed under once a second
            inst_sp = (done - d0) / (now - t0)
            sp = inst_sp if not sp else sp * 0.6 + inst_sp * 0.4
            self.dl_speed = (now, done, sp)
        if self.page.app and self.page.app["id"] == app_id:
            self.page.set_progress(done, total, self.dl_speed[2])
        c = self.cards.get(app_id)
        if c:
            c.prog.setRange(0, total or 0); c.prog.setValue(done)
            sp = self.dl_speed[2]
            c.pct.setText((f"{done * 100 // total} %" if total else f"{done / 2**20:.0f} МБ") +
                          (f" · {sp / 2**20:.1f} МБ/с" if sp > 0 else ""))

    def cancel_install(self):
        if self.job:
            self.job.cancel = True
        self.queue = []

    def _installed(self, app, err):
        self.job.wait(); self.job = None; self.installing = None
        if self.page.app and self.page.app["id"] == app["id"]:
            self.page.msg.setText(("Не получилось: " + err) if err else
                                  f"{app['name']} {core.installed(quick=True).get(app['id'], {}).get('version', '')} установлен. "
                                  "Контрольная сумма совпала.")
        if err:
            self.status.setText(f"{app['name']}: не получилось — {err}")
        self._next_in_queue()

    def uninstall(self, app):
        """In a thread like install: retries and deleting a big folder must not freeze the window."""
        if self.installing:
            return
        self.installing = app["id"]; self.page.msg.setText(f"Удаляю {app['name']}…")
        self.job = Job(self, lambda j: core.uninstall(app))
        self.job.uninstalling = True

        def done(err):
            self.job.wait(); self.job = None; self.installing = None
            if self.page.app and self.page.app["id"] == app["id"]:
                self.page.msg.setText(("Не получилось: " + err) if err else f"{app['name']} удалён.")
            if err:
                self.wipe = []; self.maint.setText(f"{app['name']}: не получилось — {err}")
            self.render(); self._next_wipe()
        self.job.ok.connect(lambda _r: done(None)); self.job.fail.connect(done)
        self.job.start(); self.render()

    def launch(self, app):
        try:
            core.launch(app)
            self.running.add(app["id"]); self.run_seen[app["id"]] = time.time()
        except (core.DockError, OSError) as e:
            self.page.msg.setText("Не получилось запустить: " + str(e))
            if self.tray and self.isHidden():
                self.tray.showMessage("Dock", f"{app['name']}: не получилось запустить — {e}",
                                      QSystemTrayIcon.Warning, 6000)
        self.render()

    def _watch_running(self):
        """Process scan runs in a thread; the result comes back to _running_seen."""
        if self.scan_job:
            return
        apps = [a for a in self.apps if a["id"] in self.inst()]
        if not apps:
            self.running = set(); return
        self.scan_job = Job(self, lambda j: set(core.running_map(apps)))
        self.scan_job.ok.connect(self._running_seen)
        self.scan_job.fail.connect(lambda _e: self._running_seen(self.running))
        self.scan_job.start()

    def _running_seen(self, alive):
        self.scan_job.wait(); self.scan_job = None
        now = time.time()
        self.scan_every = self.watch.interval() / 1000                # the interval this scan was made at
        self.watch.setInterval(3000 if self.isVisible() else 30000)   # hidden in the tray: look rarely
        for app_id in alive:                          # count time in the program, Steam-style
            last = self.run_seen.get(app_id, now)
            try:
                core.add_played(app_id, min(now - last, 2 * self.scan_every))   # after sleep/hibernate: not hours
            except core.DockError:
                pass                                       # state busy this tick: count it next time
            self.run_seen[app_id] = now
        for app_id in set(self.run_seen) - alive:
            self.run_seen.pop(app_id, None)
        if alive != self.running:
            self.running = alive; self.render()

    def end_session(self, *_):
        """Windows is logging off / shutting down: never stand in its way."""
        self.quitting = True; self.ending = True
        if self.job:
            self.job.cancel = True

    def closeEvent(self, e):
        if QApplication.instance().isSavingSession():
            self.quitting = True
        if self.tray and self.cfg["tray"] and not self.quitting:
            e.ignore(); self.hide()                   # keep living in the tray
            if not self.cfg["told_tray"]:
                self.tray.showMessage("Dock", "Dock свернулся в трей. Выйти совсем — правой кнопкой → «Выйти».",
                                      QSystemTrayIcon.Information, 5000)
                self._set("told_tray", True)
            return
        saving = QApplication.instance().isSavingSession() or self.ending
        if self.job and not saving:
            if self.isHidden():
                self.bring_up()                       # the question must not hide behind other windows
            r = QMessageBox.question(self, "Dock", "Идёт установка или удаление. Прервать и закрыть?")
            if r != QMessageBox.Yes:
                self.quitting = False; e.ignore(); return
        if self.job:
            self.job.cancel = True                    # a cancelled install leaves the old version intact
        self.queue = []; self.wipe = []
        for t in (self.watch, self.checker, self.retry, self.tray_wait):
            t.stop()
        if self.tray:
            self.tray.hide()                          # icon and window go first, then threads finish
        self.hide()
        if self.job:                                  # an install finishes or stops at the next chunk
            self.job.wait(8000) if saving else self.job.wait()
        for j in (self.load_job, self.images.job, self.scan_job):
            if j:                                     # Windows waits only a few seconds at logoff
                j.wait(1500) if saving else j.wait()
        e.accept()
        stuck = [j for j in (self.job, self.load_job, self.images.job, self.scan_job) if j and j.isRunning()]
        if stuck:                                     # only at logoff: destroying a live QThread would abort
            log.info("logoff: %d thread(s) still busy, leaving at once", len(stuck))
            hard_exit()                               # a cut-off install is undone by repair() next start
        QApplication.quit()                           # quit-on-last-window is off because of the tray


def main():
    app = QApplication(sys.argv)
    lock = core.instance_lock()                       # noqa: F841 — held for the whole run
    if not lock:
        msg = b"quit" if "--uninstall" in sys.argv else b"show"
        sock = QLocalSocket(); sock.connectToServer("DockByTheHisti")
        if sock.waitForConnected(300):
            sock.write(msg); sock.flush(); sock.waitForBytesWritten(300); sock.disconnectFromServer()
        if msg == b"show":
            return
        t = time.time()                               # removing Dock: wait for the running one to close
        while not lock and time.time() - t < 20:
            time.sleep(0.3); lock = core.instance_lock()
        if not lock:
            QMessageBox.warning(None, "Dock", "Закрой Dock (значок в трее → «Выйти») и попробуй ещё раз.")
            return
    core.repair()
    QLocalServer.removeServer("DockByTheHisti")
    server = QLocalServer(); server.setSocketOptions(QLocalServer.UserAccessOption); server.listen("DockByTheHisti")
    app.setStyleSheet(QSS)
    app.setQuitOnLastWindowClosed(False)              # the tray keeps Dock alive; quit_app() ends it
    w = Main()
    app.commitDataRequest.connect(w.end_session)      # logoff / shutdown
    def incoming():
        sock = server.nextPendingConnection()
        if sock:
            sock.readyRead.connect(lambda: w.message(bytes(sock.readAll())))
            sock.disconnected.connect(sock.deleteLater)
    server.newConnection.connect(incoming)
    if "--uninstall" in sys.argv:                     # Settings → Apps → Dock → Удалить
        w.show(); w.tabs.button(2).setChecked(True); w.stack.setCurrentIndex(2); w.remove_dock()
    elif "--welcome" in sys.argv:                     # just installed by DockSetup.exe
        w.show(); w.show_welcome()
    elif "--tray" not in sys.argv:
        w.show()
    elif not w.tray:                                  # at logon the tray may not exist yet: wait for it
        w.wait_for_tray()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
