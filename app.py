"""Dock — the hub's own launcher: store, library, verified installs and updates for Tide, Pulse, Zone and more.

Made by The_Histi
"""
import os
import sys
import time
import webbrowser

from PySide6.QtCore import QObject, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMainWindow, QMessageBox, QProgressBar, QPushButton, QScrollArea,
                               QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

import core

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
QProgressBar { background: #1b222b; border: none; border-radius: 4px; height: 8px; }
QProgressBar::chunk { background: #4aa3ff; border-radius: 4px; }
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: #2a323c; border-radius: 4px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
"""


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
        self.prog = QProgressBar(); self.prog.setTextVisible(False); self.prog.setFixedHeight(6); self.prog.hide()
        self.prog.setStyleSheet(f"QProgressBar::chunk {{ background: {app.get('accent', '#4aa3ff')}; }}")
        row.addWidget(self.prog, 1); row.addStretch()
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

    def set_progress(self, done, total):
        if total:
            self.prog.setRange(0, total); self.prog.setValue(done)
        else:
            self.prog.setRange(0, 0)
        self.prog_text.setText(f"{done / 2**20:.0f} из {total / 2**20:.0f} МБ" if total else f"{done / 2**20:.0f} МБ")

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
        self.images = Images(self); self.images.ready.connect(lambda *_: self._images_arrived())
        self.icons = {}

        root = QWidget(objectName="root"); self.setCentralWidget(root)
        v = QVBoxLayout(root); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(0)
        top = QFrame(objectName="top"); top.setFixedHeight(56); v.addWidget(top)
        th = QHBoxLayout(top); th.setContentsMargins(20, 0, 20, 0); th.setSpacing(6)
        th.addWidget(label("◆ Dock", "logo")); th.addSpacing(24)
        self.tabs = QButtonGroup(self)
        for i, name in enumerate(("Магазин", "Библиотека")):
            b = QPushButton(name, objectName="tab"); b.setCheckable(True); b.setCursor(Qt.PointingHandCursor)
            self.tabs.addButton(b, i); th.addWidget(b)
        th.addStretch()
        self.status = label("", "status"); th.addWidget(self.status)
        self.b_self = QPushButton(objectName="ghost"); self.b_self.hide(); th.addWidget(self.b_self)
        self.b_self.clicked.connect(lambda: webbrowser.open("https://github.com/szczesnycat/dock/releases/latest"))
        self.b_reload = QPushButton("Проверить обновления", objectName="ghost"); self.b_reload.clicked.connect(self.load)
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

        self.tabs.idClicked.connect(self.stack.setCurrentIndex)
        self.cards = {}
        self.load()
        self.tabs.button(1 if self.inst() else 0).setChecked(True)
        self.stack.setCurrentIndex(1 if self.inst() else 0)

        self.watch = QTimer(self, interval=3000, timeout=self._watch_running); self.watch.start()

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
                    errs[a["id"]] = str(e)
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
        ups = [a["name"] for a in self.apps if self._has_update(a)]
        stale = [r for r in self.releases.values() if not r.get("fresh")]
        if err or (res and not self.releases):
            self.status.setText("Нет связи — показываю то, что знаю")
        elif stale:
            self.status.setText("Офлайн — показываю данные прошлой проверки")
        elif ups:
            self.status.setText("Есть обновления: " + ", ".join(ups))
        else:
            self.status.setText("Всё свежее · проверено " + time.strftime("%H:%M"))
        self.render()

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
            c.prog.setVisible(busy)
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

        self.job = Job(self, lambda j: core.install(app, rel, progress=lambda d, t: j.progress.emit(d, t),
                                                    cancelled=lambda: j.cancel))
        self.job.progress.connect(lambda d, t: self._progress(app["id"], d, t))
        self.job.ok.connect(lambda _r: self._installed(app, None))
        self.job.fail.connect(lambda e: self._installed(app, e))
        self.job.start(); self.render()

    def _progress(self, app_id, done, total):
        if self.page.app and self.page.app["id"] == app_id:
            self.page.set_progress(done, total)
        c = self.cards.get(app_id)
        if c:
            c.prog.setRange(0, total or 0); c.prog.setValue(done)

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
            self.render()
        self.job.ok.connect(lambda _r: done(None)); self.job.fail.connect(done)
        self.job.start(); self.render()

    def launch(self, app):
        try:
            core.launch(app)
            self.running.add(app["id"]); self.run_seen[app["id"]] = time.time()
        except (core.DockError, OSError) as e:
            self.page.msg.setText("Не получилось запустить: " + str(e))
        self.render()

    def _watch_running(self):
        """Process scan runs in a thread; the result comes back to _running_seen."""
        if self.scan_job:
            return
        apps = [a for a in self.apps if a["id"] in self.inst()]
        self.scan_job = Job(self, lambda j: set(core.running_map(apps)))
        self.scan_job.ok.connect(self._running_seen)
        self.scan_job.fail.connect(lambda _e: self._running_seen(self.running))
        self.scan_job.start()

    def _running_seen(self, alive):
        self.scan_job.wait(); self.scan_job = None
        now = time.time()
        for app_id in alive:                          # count time in the program, Steam-style
            last = self.run_seen.get(app_id, now)
            try:
                core.add_played(app_id, min(now - last, 15))   # after sleep/hibernate: not hours
            except core.DockError:
                pass                                       # state busy this tick: count it next time
            self.run_seen[app_id] = now
        for app_id in set(self.run_seen) - alive:
            self.run_seen.pop(app_id, None)
        if alive != self.running:
            self.running = alive; self.render()

    def closeEvent(self, e):
        if self.job:
            r = QMessageBox.question(self, "Dock", "Идёт установка или удаление. Прервать и закрыть?")
            if r != QMessageBox.Yes:
                e.ignore(); return
            self.job.cancel = True
        self.queue = []
        self.watch.stop(); self.hide()
        for j in (self.job, self.load_job, self.images.job, self.scan_job):
            if j:
                j.wait()                              # network timeouts are short; never destroy a live thread
        e.accept()


def main():
    app = QApplication(sys.argv)
    lock = core.instance_lock()                       # noqa: F841 — held for the whole run
    if not lock:
        sock = QLocalSocket(); sock.connectToServer("DockByTheHisti")
        if sock.waitForConnected(300):
            sock.write(b"show"); sock.flush(); sock.waitForBytesWritten(300)
        return
    core.repair()
    QLocalServer.removeServer("DockByTheHisti")
    server = QLocalServer(); server.listen("DockByTheHisti")
    app.setStyleSheet(QSS)
    w = Main()
    server.newConnection.connect(lambda: (server.nextPendingConnection(), w.showNormal(), w.raise_(), w.activateWindow()))
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
