import sys, os, json, sqlite3, uuid, hashlib, ctypes, tempfile, unicodedata, html, shutil
from pathlib import Path
from datetime import datetime, date, timedelta
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from PySide6.QtWidgets import *
from PySide6.QtGui import *
from PySide6.QtCore import *
from PySide6.QtPrintSupport import QPrinter

MAC = sys.platform == "darwin"
WINDOWS = sys.platform == "win32"
test = "--teste" in sys.argv
if test:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
app = QApplication(sys.argv)
app.setApplicationName("Day Copy")
app.setOrganizationName("DayCopy")
UI_FONT = "Segoe UI" if WINDOWS else app.font().family()
if MAC:
    QFont.insertSubstitution("Segoe UI", UI_FONT)


def shortcut_label(value):
    return value.replace("Ctrl+", "⌘") if MAC else value


if test and WINDOWS:
    for f in ["segoeui", "segoeuib", "seguisym"]:
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + f + ".ttf")
app.setStyle("Fusion")
app.setFont(QFont(UI_FONT, 10))
app.setWindowIcon(QIcon(str(Path(__file__).with_name("DayCopy.ico"))))
loc = QLocale("pt_BR")
QLocale.setDefault(loc)
if test:
    base = Path(tempfile.mkdtemp(prefix="daycopy-test-"))
elif MAC:
    base = Path.home() / "Library" / "Application Support"
elif WINDOWS:
    base = Path(os.environ["LOCALAPPDATA"])
else:
    base = Path(QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation))
root = base / "DayCopy"
if "--privado" in sys.argv:
    root = root / "Privado"
root.mkdir(parents=True, exist_ok=True)
lock = QLockFile(str(root / "uso.lock"))
if not lock.tryLock(100):
    QMessageBox.information(None, "Day Copy", "O diário já está aberto.")
    sys.exit()
dbpath = root / "diario.db"


def uid():
    return uuid.uuid4().hex


def norm(s):
    return unicodedata.normalize("NFKD", s.lower()).encode("ascii", "ignore").decode()


def ask(title, label="", pwd=False):
    s, ok = QInputDialog.getText(
        None, title, label, QLineEdit.Password if pwd else QLineEdit.Normal
    )
    return s if ok else ""


def warn(msg):
    QMessageBox.warning(None, "Day Copy", str(msg))


def derive(p, salt):
    return hashlib.scrypt(
        p.encode(), salt=salt, dklen=32, n=32768, r=8, p=1, maxmem=128 * 1024**2
    )


class Entry(dict):
    def __init__(self, store, k, meta):
        super().__init__(meta)
        self.source = store
        self.key = k

    def __missing__(self, name):
        if name in ("html", "text"):
            return self.source.get(self.key)[name]
        raise KeyError(name)

    def full(self):
        d = self.source.get(self.key)
        d.update(self)
        return d

    def copy(self):
        return self.full()


class Store:
    def __init__(self, path, password=None):
        self.db = sqlite3.connect(path)
        self.db.executescript(
            "CREATE TABLE IF NOT EXISTS info(salt BLOB,proof BLOB);CREATE TABLE IF NOT EXISTS data(id TEXT PRIMARY KEY,value BLOB);"
        )
        row = self.db.execute("SELECT * FROM info").fetchone()
        self.salt = row[0] if row else os.urandom(16)
        if password is None:
            while True:
                password = unlock(
                    "Day Copy • Desbloquear" if row else "Crie a senha do diário",
                    "Senha local"
                    if row
                    else "Use ao menos 6 caracteres. Guarde sua senha.\nSem ela não há recuperação dos dados.",
                )
                if not password:
                    sys.exit()
                if row:
                    if self.valid(password, row[1]):
                        break
                    warn("Senha incorreta ou arquivo danificado.")
                elif len(password) >= 6 and password == ask(
                    "Confirmar", "Repita a senha", True
                ):
                    break
                else:
                    warn("Confira o tamanho e a confirmação da senha.")
        self.key = AESGCM(derive(password, self.salt))
        if not row:
            with self.db:
                self.db.execute(
                    "INSERT INTO info VALUES(?,?)",
                    (self.salt, self.pack("check", b"DayCopy")),
                )
        elif not self.valid(password, row[1]):
            raise ValueError("Senha inválida")

    def valid(self, p, proof=None):
        if proof is None:
            proof = self.db.execute("SELECT proof FROM info").fetchone()[0]
        try:
            return (
                AESGCM(derive(p, self.salt)).decrypt(proof[:12], proof[12:], b"check")
                == b"DayCopy"
            )
        except Exception:
            return False

    def pack(self, k, v):
        n = os.urandom(12)
        return n + self.key.encrypt(n, v, k.encode())

    def get(self, k, default=None, raw=False):
        r = self.db.execute("SELECT value FROM data WHERE id=?", (k,)).fetchone()
        if not r:
            return default
        v = r[0]
        b = self.key.decrypt(v[:12], v[12:], k.encode())
        return b if raw else json.loads(b)

    def index(self, k, r, cipher):
        meta = {a: v for a, v in r.items() if a not in ("html", "text")}
        meta.update(
            preview=r["text"][:180],
            words=len(r["text"].split()),
            nonce=cipher[:12].hex(),
        )
        return meta

    def entries(self):
        result = {}
        with self.db:
            for k, nonce in self.db.execute(
                "SELECT id,substr(value,1,12) FROM data WHERE id LIKE 'e%'"
            ).fetchall():
                meta = self.get("i" + k, {})
                if meta.get("nonce") != nonce.hex():
                    meta = self.index(k, self.get(k), nonce)
                    self.db.execute(
                        "INSERT OR REPLACE INTO data VALUES(?,?)",
                        ("i" + k, self.pack("i" + k, json.dumps(meta).encode())),
                    )
                result[k] = Entry(self, k, meta)
        return result

    def put(self, k, v):
        if isinstance(v, Entry):
            v = v.full()
        cipher = self.pack(
            k, v if isinstance(v, bytes) else json.dumps(v, ensure_ascii=False).encode()
        )
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO data VALUES(?,?)", (k, cipher))
            if k.startswith("e"):
                meta = self.index(k, v, cipher)
                self.db.execute(
                    "INSERT OR REPLACE INTO data VALUES(?,?)",
                    ("i" + k, self.pack("i" + k, json.dumps(meta).encode())),
                )

    def backup(self, path):
        if Path(path).resolve() == dbpath.resolve():
            raise ValueError("Escolha outro arquivo.")
        tmp = Path(str(path) + "." + uid())
        dest = sqlite3.connect(tmp)
        try:
            self.db.backup(dest)
        finally:
            dest.close()
        os.replace(tmp, path)


def box(parent, vertical=False, m=0, space=6):
    l = (QVBoxLayout if vertical else QHBoxLayout)(parent)
    l.setContentsMargins(m, m, m, m)
    l.setSpacing(space)
    return l


def button(text, fn, name="", tip=""):
    b = SoftButton(text)
    b.setObjectName(name)
    b.setCursor(Qt.PointingHandCursor)
    b.setToolTip(shortcut_label(tip))
    b.clicked.connect(lambda: fn())
    return b


def label(text, name=""):
    l = QLabel(shortcut_label(text) if text.startswith("Ctrl+") else text)
    l.setTextFormat(Qt.PlainText)
    l.setObjectName(name)
    return l


def fmtdate(dt):
    return loc.toString(dt, "dddd, d MMMM yyyy").capitalize()


class Editor(QTextEdit):
    def insertFromMimeData(self, m):
        if m.hasImage():
            self.window().photo(m.imageData())
        elif m.hasUrls():
            for u in m.urls():
                if u.isLocalFile():
                    self.window().attach(Path(u.toLocalFile()))
        else:
            self.insertPlainText(m.text())


class Canvas(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(680, 410)
        self.im = QImage(self.size(), QImage.Format_RGB32)
        self.im.fill(Qt.white)

    def paintEvent(self, e):
        QPainter(self).drawImage(0, 0, self.im)

    def mousePressEvent(self, e):
        self.last = e.position().toPoint()

    def mouseMoveEvent(self, e):
        p = QPainter(self.im)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("#167fdc"), 4, Qt.SolidLine, Qt.RoundCap))
        pt = e.position().toPoint()
        p.drawLine(self.last, pt)
        p.end()
        self.last = pt
        self.update()


import gzip, re, math, collections, io, wave
from PySide6.QtMultimedia import (
    QMediaPlayer,
    QAudioOutput,
    QAudioSource,
    QMediaDevices,
    QAudioFormat,
)
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView

assets = Path(__file__).parent
private = "--privado" in sys.argv
if test and WINDOWS:
    for name in ("seguisb", "seguiemj", "segoeuii", "georgia"):
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + name + ".ttf")
glyphs = json.loads((assets / "phosphor-charmap-1.3.0.json").read_text())
family = QFontDatabase.applicationFontFamilies(
    QFontDatabase.addApplicationFont(str(assets / "phosphor-1.3.0.ttf"))
)[0]
accent = "#1089ed"


def font(sz, b=False, face=UI_FONT):
    f = QFont(face)
    f.setPixelSize(sz)
    f.setWeight(QFont.DemiBold if b else QFont.Normal)
    return f


def ico(name, c=None, size=20):
    key = (name, c or accent, size)
    if key not in ico.cache:
        pm = QPixmap(size * 2, size * 2)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.setFont(font(size * 2 - 2, False, family))
        p.setPen(QColor(c or accent))
        if name not in glyphs and test and sys.stdout:
            print("missing", name)
        p.drawText(
            pm.rect(), Qt.AlignCenter, chr(int(glyphs.get(name, glyphs["circle"]), 16))
        )
        p.end()
        pm.setDevicePixelRatio(2)
        ico.cache[key] = QIcon(pm)
    return ico.cache[key]


ico.cache = {}


def control(name, txt, fn, style="tool", caption="", color=None):
    b = button(caption, fn, style, txt)
    b.setAccessibleName(txt)
    b.setProperty("glyph", name)
    b.setIcon(ico(name, color))
    b.setIconSize(QSize(20, 20))
    return b


def hello():
    if not WINDOWS:
        return False
    try:
        from winrt.windows.security.credentials.ui import (
            UserConsentVerifier as V,
            UserConsentVerifierAvailability as A,
            UserConsentVerificationResult as R,
        )

        if V.check_availability_async().get() != A.AVAILABLE:
            return False
        return V.request_verification_async("Desbloquear Day Copy").get() == R.VERIFIED
    except Exception:
        return False


THEMES = ["Preto", "Grafite", "Claro", "Automático"]


def effective(name, hour=None):
    if name != "Automático":
        return name
    if hour is None:
        hour = datetime.now().hour
    return "Claro" if 7 <= hour < 19 else "Grafite"


def locktheme():
    try:
        name = (root / "tema.txt").read_text(encoding="utf8")
    except OSError:
        name = "Preto"
    return effective(name if name in THEMES else "Preto")


class SoftButton(QPushButton):
    def __init__(self, text):
        super().__init__(text)
        self.motion = QVariantAnimation(self)
        self.motion.setDuration(130)
        self.motion.setEasingCurve(QEasingCurve.OutCubic)
        self.motion.valueChanged.connect(self.frame)
        self.base = None

    def scale(self, delta):
        if self.icon().isNull():
            return
        if not self.base:
            self.base = self.iconSize().width()
        self.motion.stop()
        self.motion.setStartValue(self.iconSize().width())
        self.motion.setEndValue(self.base + delta)
        self.motion.start()

    def frame(self, size):
        if self.base:
            self.setIconSize(QSize(size, size))

    def enterEvent(self, e):
        super().enterEvent(e)
        self.scale(1)

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self.scale(0)

    def mousePressEvent(self, e):
        self.scale(-2)
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        self.scale(1 if self.underMouse() else 0)
        super().mouseReleaseEvent(e)


class Popup(QMenu):
    def __init__(self, *args):
        super().__init__(*args)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowFlag(Qt.NoDropShadowWindowHint, False)

    def showEvent(self, e):
        super().showEvent(e)
        if sys.platform == "win32" and not test:
            value = ctypes.c_int(2)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(int(self.winId())), 33, ctypes.byref(value), 4
            )


class Header(QFrame):
    def __init__(self, w):
        super().__init__()
        self.w = w
        self.setObjectName("header")
        self.setFixedHeight(40)
        row = box(self, False, 0, 3)
        row.addSpacing(10)
        row.addWidget(
            control(
                "columns", "Recolher ou expandir a barra lateral • Ctrl+\\", w.collapse
            )
        )
        self.caption = label(
            "Day Copy   /   " + ("Privado" if private else "Pessoal"), "captionbar"
        )
        self.caption.setAttribute(Qt.WA_TransparentForMouseEvents)
        row.addWidget(self.caption)
        row.addStretch()
        row.addWidget(control("moon", "Escolher tema", w.themeMenu))
        row.addWidget(control("book-open", "Modo de leitura • Ctrl+R", w.reading))
        if MAC:
            return
        row.addSpacing(15)
        for g, tip, fn in [
            ("minus", "Minimizar", w.showMinimized),
            ("square", "Maximizar ou restaurar", self.maximize),
            ("x", "Fechar", w.close),
        ]:
            b = control(g, tip, fn, "closeWin" if g == "x" else "sys")
            b.setFixedSize(44, 38)
            b.setIconSize(QSize(16, 16))
            row.addWidget(b)

    def maximize(self):
        if self.w.isMaximized():
            self.w.showNormal()
        else:
            self.w.showMaximized()

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.maximize()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.w.windowHandle().startSystemMove()


class Grip(QWidget):
    def __init__(self, w, edge, cursor):
        super().__init__(w)
        self.edge = edge
        self.setCursor(cursor)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.window().windowHandle().startSystemResize(self.edge)


def rounded(pm, r=24):
    if pm.isNull():
        return pm
    ratio = pm.devicePixelRatio()
    pm.setDevicePixelRatio(1)
    result = QPixmap(pm.size())
    result.fill(Qt.transparent)
    p = QPainter(result)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(pm.rect()), r, r)
    p.setClipPath(path)
    p.drawPixmap(0, 0, pm)
    p.end()
    result.setDevicePixelRatio(ratio)
    return result


def unlock(title, msg):
    d = QDialog()
    d.setWindowTitle("Day Copy  •  " + ("Privado" if private else "Pessoal"))
    d.setFixedWidth(480)
    name = locktheme()
    dark = name != "Claro"
    bg = "#000000" if name == "Preto" else "#181d25" if dark else "#ffffff"
    fg = "#eeeeee" if dark else "#213955"
    d.setStyleSheet(
        f"QDialog{{background:{bg}}} QLabel{{color:{fg};font-size:14px}} QLineEdit{{background:{bg};color:{fg};padding:12px;border:1px solid #5985a9;border-radius:10px}} QPushButton{{color:white;background:#096dca;padding:12px;border-radius:10px;font-weight:600}}"
    )
    l = box(d, True, 26, 13)
    banner = Banner()
    banner.setFixedHeight(188)
    l.addWidget(banner)
    hero = box(banner, True, 22, 3)
    logo = label("")
    logo.setPixmap(app.windowIcon().pixmap(44, 44))
    hero.addWidget(logo)
    clock = label("")
    clock.setStyleSheet("font-size:42px;color:white;font-weight:600")
    hero.addWidget(clock)

    def tick():
        clock.setText(QTime.currentTime().toString("HH:mm"))

    t = QTimer(d)
    t.timeout.connect(tick)
    t.start(10000)
    t.timeout.connect(banner.update)
    tick()
    dt = label(fmtdate(QDate.currentDate()))
    dt.setStyleSheet("color:white")
    hero.addWidget(dt)
    l.addSpacing(10)
    h = label(title.replace("Day Copy • ", ""))
    h.setStyleSheet("font-size:19px;font-weight:600")
    l.addWidget(h)
    hint = label(msg)
    hint.setWordWrap(True)
    l.addWidget(hint)
    entry = QLineEdit()
    entry.setEchoMode(QLineEdit.Password)
    entry.setPlaceholderText("Sua senha")
    l.addWidget(entry)
    b = button("Continuar", d.accept)
    b.setDefault(True)
    l.addWidget(b)
    l.addWidget(
        label(
            [
                "Um dia de cada vez.",
                "Pequenos momentos também merecem espaço.",
                "Escreva no seu ritmo.",
            ][date.today().day % 3]
        ),
        0,
        Qt.AlignCenter,
    )
    return entry.text() if d.exec() else ""


def excerpt(r):
    return r["preview"] if isinstance(r, Entry) else r["text"]


def wordcount(r):
    return r["words"] if isinstance(r, Entry) else len(r["text"].split())


def isphoto(n):
    return n.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp"))


class Cards(QStyledItemDelegate):
    def sizeHint(self, o, i):
        return QSize(120, 114)

    def paint(self, p, o, i):
        w = self.parent().window()
        k = i.data(Qt.UserRole)
        r = w.rows[k]
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        a = o.rect.adjusted(0, 2, -1, -2)
        chosen = o.state & QStyle.State_Selected
        p.setPen(Qt.NoPen)
        p.setBrush(
            QColor(
                w.sel
                if chosen
                else w.tone
                if o.state & QStyle.State_MouseOver
                else w.bg
            )
        )
        if chosen and w.black:
            p.setPen(QPen(QColor(accent), 1.3))
            a = a.adjusted(1, 1, -1, -1)
        p.drawRoundedRect(a, 12, 12)
        p.translate(a.topLeft() + QPoint(0, 4))
        width = a.width()
        dt = QDateTime.fromString(r["dt"], Qt.ISODate)

        def draw(x, y, b, s, sz, c, bold=False):
            f = font(sz, bold)
            p.setFont(f)
            p.setPen(QColor(c))
            p.drawText(
                QRect(x, y, max(2, b), 22),
                Qt.AlignVCenter,
                QFontMetrics(f).elidedText(s, Qt.ElideRight, max(2, b)),
            )

        draw(
            14,
            8,
            width - 60,
            (
                "Hoje"
                if dt.date() == QDate.currentDate()
                else "Ontem"
                if dt.date() == QDate.currentDate().addDays(-1)
                else loc.toString(
                    dt,
                    "d MMM"
                    if dt.date().year() == QDate.currentDate().year()
                    else "d MMM yyyy",
                ).replace(".", "")
            )
            + "   ·   "
            + dt.toString("HH:mm"),
            12,
            accent if chosen else w.dim,
            True,
        )
        if r.get("pin") or r["star"]:
            ico(
                "push-pin-fill" if r.get("pin") else "star-fill",
                "#f9ab19" if r["star"] and not w.black else accent,
            ).paint(p, width - 32, 9, 17, 17)
        if w.hidden:
            p.restore()
            return
        pic = next((k for k, n in r["media"] if isphoto(n)), None)
        end = width - 28
        if pic:
            pm = w.thumb(pic)
            end -= 62
            path = QPainterPath()
            path.addRoundedRect(QRectF(width - 66, 34, 52, 52), 7, 7)
            p.setClipPath(path)
            p.drawPixmap(QRect(width - 66, 34, 52, 52), pm)
            p.setClipping(False)
        draw(
            14,
            31,
            end,
            r["title"] or excerpt(r).split("\n")[0] or "Sem título",
            16,
            w.fg,
            True,
        )
        draw(
            14,
            52,
            end,
            excerpt(r).replace("\ufffc", "").strip().replace("\n", " ") or "Sem texto",
            13,
            w.dim,
        )
        color = accent if w.black else w.cfg["books"].get(r["book"], accent)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(15, 81, 7, 7)
        draw(
            28,
            73,
            end - 16,
            r["book"] + ("   ·   " + r["tags"] if r["tags"] else ""),
            11,
            w.dim,
        )
        p.restore()


class Spell(QSyntaxHighlighter):
    words = None

    def highlightBlock(self, text):
        if not self.words:
            return
        f = QTextCharFormat()
        f.setUnderlineStyle(QTextCharFormat.SpellCheckUnderline)
        f.setUnderlineColor(QColor("#ed6778"))
        for m in re.finditer(r"[^\W\d_]{3,}", text):
            if m.group().lower() not in self.words:
                self.setFormat(
                    len(text[: m.start()].encode("utf-16-le")) // 2, len(m.group()), f
                )


class Grid(QWidget):
    def __init__(self, counts, year):
        super().__init__()
        self.counts = counts
        self.year = year
        self.setMinimumSize(620, 132)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(font(11))
        d = date(self.year, 1, 1)
        start = d - timedelta(days=d.weekday())
        s = min(15, (self.width() - 22) / 54)
        while d.year == self.year:
            x = 8 + ((d - start).days // 7) * s
            y = 24 + d.weekday() * s
            if d.day == 1:
                p.setPen(QColor("#8295ab"))
                p.drawText(
                    int(x), 15, loc.monthName(d.month, QLocale.ShortFormat).strip(".")
                )
            color = QColor(accent)
            color.setAlpha([28, 95, 150, 210, 255][min(self.counts[d], 4)])
            p.setBrush(color)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(x, y, s - 2, s - 2), 2, 2)
            d += timedelta(days=1)
        p.end()


class Ink(Canvas):
    def __init__(self):
        super().__init__()
        self.pen = QColor(accent)
        self.widthpen = 4
        self.history = []

    def mousePressEvent(self, e):
        self.history = (self.history + [self.im.copy()])[-12:]
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        p = QPainter(self.im)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(self.pen, self.widthpen, Qt.SolidLine, Qt.RoundCap))
        pt = e.position().toPoint()
        p.drawLine(self.last, pt)
        p.end()
        self.last = pt
        self.update()


class Rich(Editor):
    def loadResource(self, typ, url):
        if url.scheme() == "day":
            w = self.window()
            k = url.path()
            if w.current and any(a == k for a, b in w.rows[w.current]["media"]):
                return QImage.fromData(w.store.get(k, raw=True))
        return None

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        if self.isReadOnly():
            return
        c = self.cursorForPosition(e.position().toPoint())
        if self.textCursor().hasSelection():
            return
        c.movePosition(QTextCursor.NextCharacter, QTextCursor.KeepAnchor)
        if c.selectedText() in ["☐", "☑"]:
            c.insertText("☑" if c.selectedText() == "☐" else "☐")
        elif c.charFormat().isImageFormat():
            f = c.charFormat().toImageFormat()
            v, ok = QInputDialog.getInt(
                self, "Imagem", "Largura em pixels", int(f.width() or 300), 40, 1800
            )
            if ok:
                f.setWidth(v)
                c.setCharFormat(f)


class Banner(QFrame):
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        h = self.height()
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 19, 19)
        p.setClipPath(path)
        p.setPen(Qt.NoPen)
        night = datetime.now().hour >= 18 or datetime.now().hour < 6
        sky = QLinearGradient(0, 0, 0, h)
        sky.setColorAt(0, QColor("#163964" if night else "#278bd0"))
        sky.setColorAt(0.74, QColor("#738cd2" if night else "#90dbff"))
        sky.setColorAt(1, QColor("#ffcfae" if night else "#ffedc3"))
        p.fillRect(self.rect(), sky)
        p.setBrush(QColor("#ffefc9"))
        p.drawEllipse(QPointF(w * 0.77, 60), 27, 27)
        if night:
            for i in range(47):
                p.setBrush(QColor(255, 255, 255, 85 + i % 4 * 35))
                r = 0.65 + i % 3 * 0.32
                p.drawEllipse(QPointF((i * 109.3) % w, (i * i * 3.7 + 8) % 94), r, r)
        for i, c in enumerate(["#6385b9", "#416ba8", "#244c81", "#123765"]):
            path = QPainterPath()
            path.moveTo(0, h)
            for x in range(0, w + 3, 2):
                y = (
                    h * (0.61 + 0.09 * i)
                    + math.sin(x * 0.014 + i * 2) * 15
                    + math.sin(x * 0.026 + i * 5) * 6
                    + math.sin(x * 0.08 + i) * 1.3
                )
                path.lineTo(x, y)
            path.lineTo(w, h)
            path.closeSubpath()
            p.fillPath(path, QColor(c))
        wash = QLinearGradient(0, 0, w * 0.76, 0)
        wash.setColorAt(0, QColor(15, 48, 93, 248))
        wash.setColorAt(0.52, QColor(20, 57, 104, 194))
        wash.setColorAt(1, QColor(20, 57, 104, 0))
        p.fillRect(self.rect(), wash)
        p.end()


class DayCal(QCalendarWidget):
    def __init__(self):
        super().__init__()
        self.setDateEditEnabled(False)
        self.recolor()

    def recolor(self):
        for part, g in [("prev", "caret-left"), ("next", "caret-right")]:
            b = self.findChild(QToolButton, "qt_calendar_" + part + "month")
            if b:
                b.setArrowType(Qt.NoArrow)
                b.setIcon(ico(g))
                b.setIconSize(QSize(18, 18))

        for day in [Qt.Saturday, Qt.Sunday]:
            f = QTextCharFormat()
            f.setForeground(QColor("#7096b7"))
            self.setWeekdayTextFormat(day, f)

    def paintCell(self, p, rect, d):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        w = self.window()
        s = d == self.selectedDate()
        c = rect.center()
        p.setPen(Qt.NoPen)
        if s:
            p.setBrush(QColor(accent))
            p.drawRoundedRect(rect.adjusted(3, 1, -3, -1), 7, 7)
        p.setPen(
            QColor(
                "white"
                if s
                else "#8998a9"
                if d.month() != self.monthShown()
                else getattr(w, "fg", "#22364f")
            )
        )
        p.setFont(font(13, d == QDate.currentDate()))
        p.drawText(rect, Qt.AlignCenter, str(d.day()))
        if self.dateTextFormat(d).fontWeight() >= 600:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("white" if s else accent))
            p.drawEllipse(QPoint(c.x(), rect.bottom() - 3), 2, 2)
        p.restore()


moods = ["Muito triste", "Triste", "Neutro", "Feliz", "Muito feliz"]
faces = [
    "smiley-x-eyes",
    "smiley-sad",
    "smiley-meh",
    "smiley",
    "smiley-wink",
    "smiley-blank",
]


class Window(QMainWindow):
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.cfg = store.get(
            "cfg",
            dict(books={"Pessoal": "#2196ed"}, dark=False, templates={}, timeout=10),
        )
        backupdir = Path(self.cfg.get("backup", root))
        if not backupdir.is_absolute() or not backupdir.is_dir():
            backupdir = root
        prefix = "daycopy-" + ("privado-" if private else "pessoal-")
        auto = backupdir / (prefix + date.today().isoformat() + ".daycopy")
        if (
            not test
            and not auto.exists()
            and store.db.execute(
                "SELECT 1 FROM data WHERE id LIKE 'e%' LIMIT 1"
            ).fetchone()
        ):
            try:
                store.backup(auto)
                if backupdir == root:
                    for old in sorted(backupdir.glob(prefix + "????-??-??.daycopy"))[
                        :-3
                    ]:
                        old.unlink()
            except Exception as ex:
                warn("Não foi possível atualizar as cópias automáticas. " + str(ex))
        self.setWindowTitle("Day Copy")
        self.resize(1300, 828)
        self.setMinimumSize(990, 615)
        self.rows = store.entries()
        self.current = None
        self.loading = False
        self.mode = "Tudo"
        self.rec = None
        self.dirty = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.save)
        self.idle = QTimer(self)
        self.idle.setSingleShot(True)
        self.idle.timeout.connect(self.block)
        self.split = QSplitter()
        self.setupChrome()
        self.split.setChildrenCollapsible(False)
        self.side = QFrame()
        self.side.setObjectName("side")
        self.split.addWidget(self.side)
        self.side.setMinimumWidth(190)
        left = box(self.side, True, 14, 5)
        line = QHBoxLayout()
        logo = label("")
        logo.setPixmap(app.windowIcon().pixmap(36, 36))
        line.addWidget(logo)
        self.logo = logo
        self.logoText = label("Day Copy", "brand")
        line.addWidget(self.logoText)
        line.addStretch()
        left.addLayout(line)
        left.addSpacing(14)
        left.addWidget(
            control("plus", "Ctrl+N", self.new, "primary", "  Nova entrada", "white")
        )
        left.addSpacing(9)
        self.nav = QListWidget()
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.nav.itemClicked.connect(self.choose)
        self.nav.itemActivated.connect(self.choose)
        left.addWidget(self.nav, 1)
        left.addWidget(
            control("plus-circle", "Novo diário", self.addbook, "nav", "  Novo diário")
        )
        left.addWidget(
            control(
                "gear-six", "Opções e backup", self.options, "nav", "  Preferências"
            )
        )
        left.addWidget(control("lock", "Ctrl+L", self.block, "nav", "  Bloquear"))
        self.mid = QFrame()
        self.mid.setMinimumWidth(253)
        self.split.addWidget(self.mid)
        mid = box(self.mid, True, 15, 12)
        self.head = label("", "brand")
        mid.addWidget(self.head)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Pesquisar textos, lugares ou #tags")
        self.search.setClearButtonEnabled(True)
        mid.addWidget(self.search)
        self.calendar = DayCal()
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        self.calendar.setGridVisible(False)
        self.calendar.setMaximumHeight(240)
        mid.addWidget(self.calendar)
        self.calendar.hide()
        self.stats = label("", "muted")
        mid.addWidget(self.stats)
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setSpacing(1)
        mid.addWidget(self.list, 1)
        self.right = QFrame()
        self.split.addWidget(self.right)
        right = box(self.right, True, 28, 20)
        top = QHBoxLayout()
        right.addLayout(top)
        top.addWidget(control("columns", "Foco • F11", self.focusmode))
        self.book = QComboBox()
        self.readHint = control(
            "book-open", "Voltar ao editor", self.reading, "nav", "  Voltar ao editor"
        )
        self.readHint.hide()
        top.addWidget(self.readHint)
        top.addWidget(self.book)
        top.addStretch()
        self.star = control("star", "Favorito", self.favorite)
        top.addWidget(self.star)
        self.more = control("dots-three-bold", "Opções da entrada", self.actions)
        top.addWidget(self.more)
        self.stack = QStackedWidget()
        right.addWidget(self.stack)
        empty = QWidget()
        el = box(empty, True, 12, 14)
        el.addStretch()
        for t, n in [
            ("✎", "hero"),
            ("Um espaço para o seu dia", "brand"),
            ("O que vale a pena lembrar de hoje?", "muted"),
        ]:
            lab = label(t, n)
            lab.setAlignment(Qt.AlignCenter)
            el.addWidget(lab)
        el.addWidget(button("Escrever agora", self.new, "primary"), 0, Qt.AlignHCenter)
        el.addStretch()
        self.stack.addWidget(empty)
        page = QWidget()
        self.stack.addWidget(page)
        ed = box(page, True, 0, 12)
        self.when = QDateTimeEdit()
        self.when.setCalendarPopup(True)
        self.when.setDisplayFormat("dddd, dd 'de' MMMM 'de' yyyy   •   HH:mm")
        ed.addWidget(self.when)
        self.title = QLineEdit()
        self.title.setObjectName("title")
        self.title.setPlaceholderText("Título")
        ed.addWidget(self.title)
        bar = QHBoxLayout()
        bar.setSpacing(2)
        self.strip = QFrame()
        self.strip.setObjectName("strip")
        self.strip.setLayout(bar)
        bar.setContentsMargins(7, 5, 7, 5)
        ed.addWidget(self.strip)
        for title, tip, fn in [
            (
                "B",
                "Negrito",
                lambda: self.body.setFontWeight(
                    400 if self.body.fontWeight() >= 600 else 700
                ),
            ),
            (
                "I",
                "Itálico",
                lambda: self.body.setFontItalic(not self.body.fontItalic()),
            ),
            (
                "U",
                "Sublinhar",
                lambda: self.body.setFontUnderline(not self.body.fontUnderline()),
            ),
            (
                "H",
                "Título",
                lambda: self.body.setFontPointSize(
                    12 if self.body.fontPointSize() > 15 else 19
                ),
            ),
            (
                "• ≡",
                "Lista",
                lambda: self.body.textCursor().createList(QTextListFormat.ListDisc),
            ),
            (
                "1.",
                "Lista numerada",
                lambda: self.body.textCursor().createList(QTextListFormat.ListDecimal),
            ),
            ("☐", "Tarefa", lambda: self.body.insertPlainText("☐ ")),
            (" + ", "Anexar arquivos", self.files),
            ("✎", "Desenhar", self.draw),
        ]:
            b = button(title, fn, "tool", tip)
            bar.addWidget(b)
        self.mic = button("Áudio", self.record, "tool", "Gravar áudio")
        bar.addWidget(self.mic)
        bar.addStretch()
        self.body = Rich()
        self.body.setAcceptDrops(True)
        self.body.setPlaceholderText("Comece a escrever…")
        self.body.setObjectName("body")
        ed.addWidget(self.body, 1)
        self.media = QListWidget()
        self.media.setFlow(QListView.LeftToRight)
        self.media.setMaximumHeight(88)
        self.media.setIconSize(QSize(82, 62))
        self.media.itemDoubleClicked.connect(self.preview)
        ed.addWidget(self.media)
        self.chips = QWidget()
        self.chiprow = box(self.chips, False, 0, 5)
        ed.addWidget(self.chips)
        self.tags = QLineEdit()
        self.tags.textChanged.connect(self.colorlabels)
        self.tags.setPlaceholderText("# Etiquetas separadas por vírgula")
        self.tags.hide()
        self.place = QLineEdit()
        self.place.setPlaceholderText("Local e clima • preenchimento manual")
        foot = QHBoxLayout()
        ed.removeWidget(self.chips)
        foot.addWidget(self.chips, 1)
        self.place.setMaximumWidth(210)
        self.place.setAlignment(Qt.AlignRight)
        foot.addWidget(self.place)
        ed.addLayout(foot)
        self.status = label("", "bottom")
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.place.setObjectName("place")
        ed.addWidget(self.status)
        self.split.setSizes([212, 325, 723])
        self.list.currentItemChanged.connect(self.select)
        self.search.textChanged.connect(self.refresh)
        self.calendar.selectionChanged.connect(
            lambda: self.refresh() if self.mode == "Calendário" else None
        )
        for sig in [
            self.title.textChanged,
            self.body.textChanged,
            self.tags.textChanged,
            self.place.textChanged,
            self.when.dateTimeChanged,
            self.book.currentTextChanged,
        ]:
            sig.connect(self.changed)
        for key, fn in [
            ("Ctrl+N", self.new),
            (
                "Ctrl+S",
                lambda: (
                    (self.save(), self.notify("Salvo neste computador"))
                    if self.current
                    else None
                ),
            ),
            ("Ctrl+L", self.block),
            ("Ctrl+F", self.search.setFocus),
            ("F11", self.focusmode),
        ]:
            QShortcut(QKeySequence(key), self, activated=fn)
        self.layoutBar = bar
        self.setup(bar, top, ed, mid, left)
        self.when.setMinimumWidth(230)
        self.when.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.split.setStretchFactor(2, 1)
        self.strip.setMinimumWidth(0)
        self.strip.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.theme()
        self.setCompact(self.cfg.get("compact", False))
        self.refresh()
        app.installEventFilter(self)
        self.resetidle()
        if not test:
            self.goto("Início")

    def colorlabels(self):
        while self.chiprow.count():
            old = self.chiprow.takeAt(0).widget()
            if old:
                old.deleteLater()
        colors = (
            ["#0872c3", "#00735d", "#7150bc", "#a44572", "#a4551b"]
            if not self.cfg["dark"]
            else ["#78c8ff", "#63e9c4", "#c5a0ff", "#ff94c2", "#ffc46c"]
        )
        if self.black:
            colors = [accent]
        tags = list(
            dict.fromkeys(
                t.strip().lstrip("#")
                for t in self.tags.text().split(",")
                if t.strip().lstrip("#")
            )
        )
        self.chips.setVisible(bool(tags))
        for i, n in enumerate(tags[:4]):
            c = QColor(colors[i % len(colors)])

            def filtertag(n=n):
                self.goto("Tudo")
                self.search.setText("#" + n)

            b = button("# " + (n[:9] + "…" if len(n) > 10 else n), filtertag, "tool", n)
            b.setStyleSheet(
                f"QPushButton{{font-size:12px;color:{c.name()};background:rgba({c.red()},{c.green()},{c.blue()},24);padding:4px 8px;border-radius:9px}}"
            )
            if self.black:
                b.setStyleSheet(
                    "QPushButton{background:black;border:1px solid #2f445c;color:#56b3ff;font-size:12px;padding:4px 8px;border-radius:9px}"
                )
            self.chiprow.addWidget(b)
        if len(tags) > 4:
            self.chiprow.addWidget(label("+" + str(len(tags) - 4), "muted"))
        add = control(
            "plus-circle", "Editar etiquetas", self.edittags, "tool", "", self.dim
        )
        add.setIconSize(QSize(16, 16))
        self.chiprow.addWidget(add)
        self.chips.show()
        self.chiprow.addStretch()

    def edittags(self):
        t, ok = QInputDialog.getText(
            self, "Etiquetas", "Separe as etiquetas por vírgulas", text=self.tags.text()
        )
        if ok:
            self.tags.setText(t)

    def setup(self, bar, top, ed, mid, left):
        self.hub = QScrollArea()
        self.hub.setWidgetResizable(True)
        self.hub.setFrameShape(QFrame.NoFrame)
        self.split.addWidget(self.hub)
        self.hub.hide()
        self.split.setSizes([218, 333, 730, 0])
        self.nav.setIconSize(QSize(21, 21))
        self.nav.setObjectName("navlist")
        self.nav.setSpacing(1)
        self.list.setItemDelegate(Cards(self.list))
        self.list.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.list.setMouseTracking(True)
        self.stats.setObjectName("muted")
        self.search.setPlaceholderText("Buscar no diário")
        self.search.addAction(
            ico("magnifying-glass", "#8496aa"), QLineEdit.LeadingPosition
        )
        self.tags.addAction(ico("tag"), QLineEdit.LeadingPosition)
        self.place.addAction(ico("map-pin"), QLineEdit.LeadingPosition)
        self.tags.setPlaceholderText("Etiquetas separadas por vírgulas")
        self.place.setPlaceholderText("Local e clima")
        self.head.setObjectName("heading")
        self.head.setWordWrap(True)
        sort = control("sliders-horizontal", "Filtros e ordem", self.filters)
        h = QHBoxLayout()
        mid.removeWidget(self.head)
        h.addWidget(self.head, 1)
        h.addWidget(sort)
        mid.insertLayout(0, h)
        self.bubble = QFrame(self.body.viewport())
        self.bubble.setObjectName("bubble")
        l = box(self.bubble, False, 4, 1)
        self.bubble.hide()
        for i, n in enumerate(
            [
                "text-bolder",
                "text-italic",
                "text-underline",
                "text-h",
                "list-bullets",
                "list-numbers",
                "check-square",
                "paperclip",
                "pencil-simple",
                "microphone",
            ]
        ):
            b = bar.itemAt(i).widget()
            b.setText("")
            b.setIcon(ico(n))
            b.setIconSize(QSize(19, 19))
            b.setProperty("glyph", n)
            b.setAccessibleName(b.toolTip())
            b.setFocusPolicy(Qt.NoFocus)
            if i < 4:
                l.addWidget(control(n, b.toolTip(), b.click))
            if i < 3:
                QShortcut(
                    QKeySequence(["Ctrl+B", "Ctrl+I", "Ctrl+U"][i]),
                    self.body,
                    activated=b.click,
                )
        self.body.selectionChanged.connect(self.floatbar)
        self.body.verticalScrollBar().valueChanged.connect(self.bubble.hide)
        bar.insertWidget(
            4, control("text-aa", "Tipografia, tabela e cores", self.formatting)
        )
        bar.insertWidget(8, control("smiley", "Emojis", self.emojis))
        for index in (9, 5):
            sep = QFrame()
            sep.setObjectName("divider")
            sep.setFixedSize(1, 18)
            bar.insertSpacing(index, 6)
            bar.insertWidget(index, sep)
            bar.insertSpacing(index, 6)
        self.mood = control("smiley", "Registrar humor", self.feeling)
        top.insertWidget(3, self.mood)
        self.spell = Spell(self.body.document())
        self.spell.setParent(self.body)
        self.when.setDisplayFormat("dddd, d 'de' MMMM 'de' yyyy    ·    HH:mm")
        self.tags.setClearButtonEnabled(True)
        self.place.setClearButtonEnabled(True)
        self.search.returnPressed.connect(self.list.setFocus)
        self.nav.setContextMenuPolicy(Qt.CustomContextMenu)
        self.nav.customContextMenuRequested.connect(self.bookmenu)
        self.setWindowTitle(
            "Day Copy 2.2   •   " + ("Privado" if private else "Diário pessoal")
        )
        self.hubmode = ""
        self.fx = None
        self.rev = set()
        self.cache = {}
        self.order = False
        self.filter = {}
        self.hidden = False
        self.cfg.setdefault("habits", {})
        self.cfg.setdefault("goals", {})
        self.cfg.setdefault("folders", {})

    def floatbar(self):
        if self.reader:
            return
        if not self.body.textCursor().hasSelection() or self.loading:
            self.bubble.hide()
            return
        r = self.body.cursorRect()
        self.bubble.adjustSize()
        self.bubble.move(
            max(0, min(r.x(), self.body.viewport().width() - self.bubble.width())),
            r.bottom() + 6 if r.y() < 48 else r.y() - 46,
        )
        self.bubble.show()

    def theme(self):
        global accent
        self.active = effective(self.cfg["theme"])
        self.black = self.active == "Preto"
        self.cfg["dark"] = dark = self.active != "Claro"
        try:
            (root / "tema.txt").write_text(self.cfg["theme"], encoding="utf8")
        except OSError:
            pass

        accent = self.cfg.get("accent", "#56b3ff" if dark else "#0876d6")
        self.bg, self.tone, self.fg, self.dim, self.sel, line = (
            ("#181d25", "#202733", "#eaf2fa", "#a4b5ca", "#173c60", "#2c394a")
            if dark
            else ("#ffffff", "#f5f8fc", "#1b3148", "#576f86", "#e4f1ff", "#e4ebf3")
        )
        if self.black:
            self.bg = self.tone = self.sel = "#000000"
            self.fg = "#f2f2f2"
            self.dim = "#b0b0b0"
            line = "#272727"
            accent = "#56b3ff"
        self.line = line
        pal = app.palette()
        for role, color in [
            (QPalette.Base, self.bg),
            (QPalette.Window, self.bg),
            (QPalette.Button, self.tone),
            (QPalette.Text, self.fg),
            (QPalette.WindowText, self.fg),
            (QPalette.ButtonText, self.fg),
            (QPalette.Highlight, "#096dca"),
            (QPalette.HighlightedText, "white"),
            (QPalette.PlaceholderText, self.dim),
        ]:
            pal.setColor(role, QColor(color))
        app.setPalette(pal)
        bg, tone, fg, dim, sel = self.bg, self.tone, self.fg, self.dim, self.sel
        app.setStyleSheet(f"""
  QWidget{{font:14px '{UI_FONT}';color:{fg};selection-background-color:{accent};selection-color:white}}
  QMainWindow,QDialog,QMenu,QListWidget,QTextEdit,QScrollArea,QScrollArea>QWidget>QWidget,QComboBox QAbstractItemView{{background:{bg}}}
  QFrame#side,QListWidget#navlist,QFrame#tile{{background:{tone};border-radius:12px}}
  QFrame#side{{border-radius:0px}}
  QFrame#strip{{background:{tone};border-radius:11px}}
  QFrame#divider{{background:{line}}}
  QLineEdit#place{{background:transparent;color:{dim};font-size:13px}}
  QLabel#bottom{{border-top:1px solid {line};font-size:12px;color:{dim};padding:12px 2px 0 2px}}
  QLabel#caption{{font-size:14px;color:#c9e3ff}}
  QLabel#bannerbig{{font-size:34px;color:white;font-weight:600}}
  QLabel#quote{{font-size:16px;color:white}}
  QLabel#metric{{font-size:24px;font-weight:600}}
  QFrame#bubble{{background:{tone};border-radius:10px;border:1px solid {line}}}
  QSplitter::handle{{width:1px;background:{line}}}
  QListWidget,QTextEdit,QLineEdit,QDateTimeEdit,QComboBox,QPushButton,QSpinBox,QDateEdit{{border:none;padding:8px;border-radius:8px}}
  QLineEdit,QComboBox,QSpinBox,QDateEdit{{background:{tone};padding:9px}}
  QLineEdit:focus{{background:{sel}}}
  QComboBox::drop-down,QDateTimeEdit::drop-down{{border:0;width:15px}}
  QDateTimeEdit{{background:transparent;color:{dim};font-weight:500;padding:3px}}
  QListWidget{{padding:0;outline:none}}
  QListWidget::item{{padding:8px;border-radius:8px}}
  QListWidget#navlist::item{{padding:6px 9px}}
  QListWidget::item:hover,QPushButton:hover,QMenu::item:selected{{background:{sel}}}
  QListWidget::item:selected,QListWidget#navlist::item:selected{{background:{sel};color:{accent};font-weight:600}}
  QPushButton{{background:transparent;font-weight:500;padding:8px 12px}}
  QPushButton#tool{{padding:5px;min-width:18px}}
  QPushButton#nav{{text-align:left;color:{dim};padding:7px}}
  QPushButton#primary{{background:{"#096dca" if dark else accent};color:white;font-weight:600;padding:11px 17px;border-radius:10px}}
  QPushButton#primary:hover{{background:{QColor(accent).darker(112).name()}}}
  QLabel#brand,QLabel#heading{{font-size:21px;font-weight:600;padding:4px}}
  QLabel#muted{{font-size:12px;color:{dim};padding:3px}}
  QLabel#hero{{font-size:32px;font-weight:600;color:{fg}}}
  QLabel#section{{font-size:16px;font-weight:600;padding:4px 0}}
  QLineEdit#title{{font-size:33px;font-weight:600;background:transparent;padding:3px}}
  QTextEdit#body{{font-family:"{self.cfg.get("face", UI_FONT)}";font-size:{self.cfg.get("size", 19)}px;padding:1px}}
  QMenu{{padding:6px;border:1px solid {line};border-radius:11px}}
  QWidget#shell{{background:{bg};border:1px solid {line}}}
  QFrame#header{{background:{bg};border-bottom:1px solid {line}}}
  QLabel#captionbar{{color:{dim};font-size:12px;font-weight:600;padding-left:7px}}
  QPushButton#sys,QPushButton#closeWin{{border-radius:0;padding:2px}}
  QPushButton#closeWin:hover{{background:#d84453}}
  QLabel#notice{{color:white;background:#096dca;padding:10px 19px;border-radius:14px}}
  QRadioButton,QCheckBox{{padding:5px}}
  QRadioButton::indicator,QCheckBox::indicator{{width:15px;height:15px;border:1px solid {dim};border-radius:8px;background:{bg}}}
  QCheckBox::indicator{{border-radius:4px}}
  QRadioButton::indicator:checked,QCheckBox::indicator:checked{{background:{accent};border:1px solid {accent}}}
  QRadioButton:checked{{color:{accent};font-weight:600}}
  QPushButton:pressed{{background:{line}}}
  QMenu::separator{{background:{line};height:1px}} QMenu::item{{padding:8px 22px;border-radius:6px}}
  QCalendarWidget QWidget#qt_calendar_navigationbar{{background:{tone};border-radius:8px}} QCalendarWidget QTableView{{background:{bg};alternate-background-color:{tone};border:0;outline:none}} QCalendarWidget QToolButton{{color:{accent};background:{tone}}}
  QScrollBar:vertical{{background:transparent;width:7px}}QScrollBar::handle:vertical{{background:{line};border-radius:3px;min-height:26px}}
  QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{{height:0}}
  QProgressBar{{border:0;background:{tone};border-radius:5px;height:10px}}QProgressBar::chunk{{background:{accent};border-radius:5px}}
  """)
        if self.black:
            app.setStyleSheet(
                app.styleSheet()
                + """
            QFrame#strip,QFrame#tile,QLineEdit,QComboBox,QDateEdit,QSpinBox,QPlainTextEdit{background:#000000;border:1px solid #292929}
            QLineEdit#title,QLineEdit#place,QDateTimeEdit{background:black;border:none}
            QLineEdit:focus,QComboBox:focus,QListWidget#navlist::item:selected{border:1px solid #56b3ff}
            QLineEdit#title:focus{border:none}
            QPushButton:hover,QListWidget::item:hover,QMenu::item:selected{color:#56b3ff;background:#000000}
            QPushButton#primary:hover{background:#0876d6;color:white}
            QScrollBar::handle:vertical{background:#454545}
            QFrame#tile,QFrame#strip{border-radius:12px}
            """
            )
        for b in self.findChildren(QPushButton):
            if b.property("glyph"):
                b.setIcon(
                    ico(
                        b.property("glyph"),
                        "white" if b.objectName() == "primary" else self.dim,
                    )
                )
        self.calendar.recolor()
        self.colorlabels()
        if self.cfg.get("spell") and not getattr(self.spell, "words", None):
            self.spelling(True)
        if not test and sys.platform == "win32":
            try:
                for att, v in [(20, int(dark)), (38, 1 if self.black else 2)]:
                    val = ctypes.c_int(v)
                    ctypes.windll.dwmapi.DwmSetWindowAttribute(
                        ctypes.c_void_p(int(self.winId())), att, ctypes.byref(val), 4
                    )
            except Exception:
                pass

    def navigation(self):
        self.nav.clear()

        def item(t, k, g, c=None):
            if self.black and c:
                c = accent
            a = QListWidgetItem(
                ico(g, c or (accent if k == self.mode else self.dim)),
                "" if self.compact else "  " + t,
            )
            a.setData(Qt.UserRole, k)
            a.setToolTip(t)
            self.nav.addItem(a)
            if k == self.mode:
                self.nav.setCurrentItem(a)

        for n, k, g in [
            ("Início", "Início", "house"),
            ("Linha do tempo", "Tudo", "rows"),
            ("Hoje", "Hoje", "sun"),
            ("Calendário", "Calendário", "calendar-blank"),
            ("Favoritos", "Favoritos", "star"),
            ("Galeria", "Galeria", "image-square"),
            ("Neste dia", "Neste dia", "clock-counter-clockwise"),
            ("Estatísticas", "Estatísticas", "chart-bar"),
            ("Hábitos e metas", "Hábitos", "target"),
            ("Cápsulas", "Cápsulas", "hourglass"),
            ("Lixeira", "Lixeira", "trash"),
        ]:
            item(n, k, g)

        def section(t):
            if self.compact:
                return
            a = QListWidgetItem("  " + t)
            a.setFlags(Qt.NoItemFlags)
            a.setFont(font(11, True))
            a.setForeground(QColor(self.dim))
            self.nav.addItem(a)

        last = None
        for b in sorted(
            self.cfg["books"], key=lambda b: self.cfg["folders"].get(b, "")
        ):
            f = self.cfg["folders"].get(b, "")
            if f != last:
                section(f.upper() or "DIÁRIOS")
                last = f
            item(b, "@" + b, "book-bookmark-fill", self.cfg["books"][b])
        self.loading = True
        self.book.clear()
        for n, c in self.cfg["books"].items():
            self.book.addItem(ico("book-bookmark-fill", accent if self.black else c), n)
        self.loading = False

    def thumb(self, k):
        if k not in self.cache:
            pm = QPixmap()
            pm.loadFromData(self.store.get(k, raw=True))
            pm = pm.scaled(
                252, 252, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
            )
            pm = pm.copy((pm.width() - 252) // 2, (pm.height() - 252) // 2, 252, 252)
            pm.setDevicePixelRatio(2)
            if len(self.cache) > 120:
                self.cache.pop(next(iter(self.cache)))
            self.cache[k] = rounded(pm, 30)
        return self.cache[k]

    def bookmenu(self, pos):
        a = self.nav.itemAt(pos)
        k = a.data(Qt.UserRole) if a else None
        if not k or not k.startswith("@"):
            return
        n = k[1:]
        m = Popup(self)
        folder = m.addAction("Mover para pasta…")
        color = m.addAction("Cor do diário…")
        choice = m.exec(QCursor.pos())
        if choice == folder:
            t, ok = QInputDialog.getText(
                self,
                "Organizar diário",
                "Pasta (em branco para remover)",
                text=self.cfg["folders"].get(n, ""),
            )
            if ok:
                self.cfg["folders"][n] = t.strip()
        elif choice == color:
            c = QColorDialog.getColor(QColor(self.cfg["books"][n]), self)
            if c.isValid():
                self.cfg["books"][n] = c.name()
        self.config()
        self.goto(self.mode)

    def filters(self):
        d = QDialog(self)
        d.setWindowTitle("Filtrar entradas")
        l = box(d, True, 20)
        d.setMinimumWidth(350)
        fields = {}
        for k, t, opts in [
            ("book", "Diário", list(self.cfg["books"])),
            ("mood", "Humor", moods),
            ("type", "Conteúdo", ["Com anexos", "Fixadas", "Favoritas"]),
        ]:
            l.addWidget(label(t))
            w = QComboBox()
            w.addItems(["Todos"] + opts)
            w.setCurrentText(self.filter.get(k, "Todos"))
            fields[k] = w
            l.addWidget(w)
        asc = QCheckBox("Mais antigas primeiro")
        asc.setChecked(self.order)
        l.addWidget(asc)
        for k, t in [("from", "Desde"), ("to", "Até")]:
            v = QLineEdit(self.filter.get(k, ""))
            v.setPlaceholderText(t + " • AAAA-MM-DD")
            fields[k] = v
            l.addWidget(v)
        l.addWidget(button("Aplicar", d.accept, "primary"))
        l.addWidget(button("Limpar filtros", lambda: d.done(2)))
        ok = d.exec()
        if not ok:
            return
        self.filter = (
            {
                k: (w.text() if isinstance(w, QLineEdit) else w.currentText())
                for k, w in fields.items()
            }
            if ok == 1
            else {}
        )
        self.order = ok == 1 and asc.isChecked()
        self.refresh()

    def passes(self, r):
        f = self.filter
        typ = f.get("type")
        return (
            f.get("book", "Todos") in ("Todos", r["book"])
            and f.get("mood", "Todos") in ("Todos", r.get("mood"))
            and (typ != "Com anexos" or r["media"])
            and (typ != "Fixadas" or r.get("pin"))
            and (typ != "Favoritas" or r["star"])
            and f.get("from", "") <= r["dt"][:10] <= (f.get("to") or "9999")
        )

    def fade(self, w):
        if test:
            return
        fx = QGraphicsOpacityEffect(w)
        w.setGraphicsEffect(fx)
        a = QPropertyAnimation(fx, b"opacity", fx)
        a.setDuration(165)
        a.setStartValue(0.35)
        a.setEndValue(1.0)
        a.finished.connect(
            lambda: QTimer.singleShot(
                0,
                lambda: w.setGraphicsEffect(None) if w.graphicsEffect() == fx else None,
            )
        )
        a.start()

    def layoutmode(self, k):
        h = k in ["Início", "Estatísticas", "Galeria", "Hábitos", "Cápsulas"]
        self.hubmode = k if h else ""
        self.hub.setVisible(h)
        self.mid.setVisible(not h)
        self.right.setVisible(not h)
        if h:
            self.split.setSizes(
                [self.side.width(), 0, 0, max(700, self.width() - self.side.width())]
            )
        elif self.split.sizes()[1] < 100 or self.split.sizes()[2] < 100:
            self.split.setSizes([218, 333, max(490, self.width() - 551), 0])
        if h:
            self.home(k)
        self.fade(self.hub if h else self.right)
        return h

    def jump(self, k):
        self.filter = {}
        self.goto("Tudo")
        self.refresh(target=k)

    def home(self, m):
        w = QWidget()
        l = box(w, True, 32, 14)
        self.hub.setWidget(w)
        today = date.today()
        rows = sorted(
            [(k, r) for k, r in self.rows.items() if not r["trash"]],
            key=lambda p: p[1]["dt"],
            reverse=True,
        )
        counts = collections.Counter(date.fromisoformat(r["dt"][:10]) for k, r in rows)

        def line():
            h = QHBoxLayout()
            h.setSpacing(14)
            l.addLayout(h)
            return h

        def section(t):
            l.addWidget(label(t, "section"))

        def tile(h, value, txt, g):
            f = QFrame()
            f.setObjectName("tile")
            v = box(f, False, 18, 12)
            icon = label("")
            col = {
                "notebook": "#247ee4",
                "fire": "#eb8542",
                "text-align-left": "#8770d8",
                "image": "#179e91",
            }.get(g, accent)
            if self.black:
                col = accent
            icon.setPixmap(ico(g, col, 26).pixmap(26, 26))
            icon.setFixedSize(46, 46)
            icon.setAlignment(Qt.AlignCenter)
            icon.setStyleSheet(
                "background:" + col + ";border-radius:15px".replace(";", ";")
                if False
                else f"background:rgba({QColor(col).red()},{QColor(col).green()},{QColor(col).blue()},28);border-radius:15px"
            )
            if self.black:
                icon.setStyleSheet("background:black")
            v.addWidget(icon)
            labels = QVBoxLayout()
            labels.setSpacing(0)
            labels.addWidget(label(str(value), "metric"))
            labels.addWidget(label(txt, "muted"))
            v.addLayout(labels, 1)
            h.addWidget(f, 1)

        def record(k, r):
            h = line()
            dt = QDateTime.fromString(r["dt"], Qt.ISODate)
            b = control(
                "book-bookmark",
                r["book"],
                lambda: self.jump(k),
                "nav",
                "  "
                + (r["title"] or excerpt(r) or "Sem título").replace("\n", " ")[:48],
                accent if self.black else self.cfg["books"].get(r["book"]),
            )
            h.addWidget(b, 1)
            h.addWidget(label(loc.toString(dt, "dd MMM yyyy"), "muted"))

        streak = best = seq = 0
        prev = None
        for d in sorted(counts):
            seq = seq + 1 if prev and (d - prev).days == 1 else 1
            best = max(best, seq)
            prev = d
        while today - timedelta(days=streak) in counts:
            streak += 1
        if m == "Início":
            hour = datetime.now().hour
            g = "Bom dia" if hour < 12 else "Boa tarde" if hour < 18 else "Boa noite"
            banner = Banner()
            banner.setMinimumHeight(178)
            v = box(banner, True, 30, 4)
            l.addWidget(banner)
            v.addWidget(label(fmtdate(QDate.currentDate()).upper(), "caption"))
            v.addWidget(label(g, "bannerbig"))
            v.addWidget(
                label(
                    [
                        "O que fez você sorrir hoje?",
                        "Que detalhe do dia merece ficar na memória?",
                        "O que você aprendeu sobre si hoje?",
                        "Que momento você gostaria de reviver?",
                    ][today.toordinal() % 4],
                    "quote",
                )
            )
            h = line()
            tile(h, len(rows), "Entradas", "notebook")
            tile(h, streak, "Dias seguidos", "fire")
            tile(h, sum(wordcount(r) for k, r in rows), "Palavras", "text-align-left")
            tile(
                h,
                sum(isphoto(n) for k, r in rows for a, n in r["media"]),
                "Fotos",
                "image",
            )
            h = line()
            left = QVBoxLayout()
            h.addLayout(left, 1)
            left.addWidget(label("Últimas entradas", "section"))
            for k, r in rows[:5]:
                row = QHBoxLayout()
                b = control(
                    "book-open",
                    r["book"],
                    lambda k=k: self.jump(k),
                    "nav",
                    "   " + r["title"][:37],
                    accent if self.black else self.cfg["books"][r["book"]],
                )
                row.addWidget(b, 1)
                row.addWidget(
                    label(
                        loc.toString(
                            QDate.fromString(r["dt"][:10], Qt.ISODate), "d MMM"
                        ).replace(".", ""),
                        "muted",
                    )
                )
                row.addSpacing(22)
                left.addLayout(row)
            if not rows:
                left.addWidget(
                    label("Escreva a primeira página do seu diário.", "muted")
                )
            left.addStretch()
            cal = DayCal()
            cal.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
            cal.setFixedSize(328, 238)
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(accent))
            fmt.setFontWeight(700)
            for d in counts:
                cal.setDateTextFormat(QDate(d), fmt)
            cal.clicked.connect(
                lambda d: (self.calendar.setSelectedDate(d), self.goto("Calendário"))
            )
            h.addWidget(cal)
            section("Neste dia em outros anos")
            past = [
                (k, r)
                for k, r in rows
                if r["dt"][5:10] == today.isoformat()[5:]
                and r["dt"][:10] < today.isoformat()
            ]
            for k, r in past[:3]:
                record(k, r)
            if not past:
                l.addWidget(
                    label(
                        "Suas recordações aparecerão aqui a cada aniversário.", "muted"
                    )
                )
            section("Metas pessoais")
            for n, (v, total) in self.cfg["goals"].items():
                l.addWidget(label(f"{n}    {v} / {total}"))
            l.addWidget(
                control(
                    "target",
                    "Hábitos e metas",
                    lambda: self.goto("Hábitos"),
                    "nav",
                    "  Gerenciar hábitos e metas",
                )
            )
        elif m == "Galeria":
            l.addWidget(label("Galeria", "hero"))
            last = None
            count = 0
            for k, r in rows:
                for a, n in r["media"]:
                    month = r["dt"][:7]
                    if month != last:
                        section(
                            loc.toString(
                                QDate.fromString(month + "-01", "yyyy-MM-dd"),
                                "MMMM yyyy",
                            ).capitalize()
                        )
                        grid = QGridLayout()
                        grid.setAlignment(Qt.AlignLeft)
                        l.addLayout(grid)
                        last = month
                        idx = 0
                    b = button(
                        "",
                        lambda k=k, a=a, n=n: self.viewer(k, a, n),
                        "tool",
                        n + "  •  " + r["dt"][:10],
                    )
                    b.setIcon(
                        QIcon(self.thumb(a)) if isphoto(n) else ico("file", size=42)
                    )
                    b.setIconSize(QSize(126, 126))
                    b.setFixedSize(138, 138)
                    cols = max(
                        3, min(7, (self.width() - self.side.width() - 90) // 148)
                    )
                    grid.addWidget(b, idx // cols, idx % cols)
                    idx += 1
                    count += 1
            if not count:
                l.addWidget(
                    label(
                        "Adicione fotos, vídeos ou documentos a uma entrada para vê-los aqui.",
                        "muted",
                    )
                )
        elif m == "Estatísticas":
            h = line()
            h.addWidget(label("Retrospectiva", "hero"))
            h.addStretch()
            years = QComboBox()
            years.addItems(
                sorted({str(d.year) for d in counts} | {str(today.year)}, reverse=True)
            )
            years.setCurrentText(str(getattr(self, "year", today.year)))
            h.addWidget(years)

            def change(t):
                self.year = int(t)
                self.home(m)

            years.currentTextChanged.connect(change)
            year = int(years.currentText())
            annual = [(k, r) for k, r in rows if r["dt"].startswith(str(year))]
            h = line()
            tile(h, len(annual), "Entradas no ano", "notebook")
            tile(h, sum(wordcount(r) for k, r in annual), "Palavras", "text-t")
            tile(h, best, "Recorde de dias", "trophy")
            tile(
                h,
                sum(isphoto(n) for k, r in annual for a, n in r["media"]),
                "Fotos",
                "image",
            )
            section("Frequência de escrita")
            l.addWidget(Grid(counts, year))
            section("Entradas e humor por mês")
            for month in range(1, 13):
                part = [r for k, r in annual if int(r["dt"][5:7]) == month]
                h = line()
                name = label(loc.monthName(month).capitalize())
                name.setFixedWidth(85)
                h.addWidget(name)
                bar = QProgressBar()
                bar.setRange(0, max(len(annual), 1))
                bar.setTextVisible(False)
                bar.setValue(len(part))
                h.addWidget(bar, 1)
                values = [
                    moods.index(r["mood"]) for r in part if r.get("mood") in moods
                ]
                t = label(
                    str(len(part))
                    + "    "
                    + (moods[round(sum(values) / len(values))] if values else "—"),
                    "muted",
                )
                t.setFixedWidth(128)
                h.addWidget(t)
            if annual:
                peak = max((d for d in counts if d.year == year), key=counts.get)
                section("Dia com mais registros  ·  " + peak.strftime("%d/%m/%Y"))
            section("Linha da vida  ·  favoritas e fixadas")
            for k, r in annual[::-1]:
                if r["star"] or r.get("pin"):
                    record(k, r)
        elif m == "Hábitos":
            l.addWidget(label("Hábitos e metas", "hero"))
            section("Últimos sete dias")
            for n, dates in self.cfg["habits"].items():
                h = line()
                h.addWidget(label(n), 1)
                for j in reversed(range(7)):
                    d = (today - timedelta(days=j)).isoformat()

                    def mark(d=d, dates=dates):
                        if d in dates:
                            dates.remove(d)
                        else:
                            dates.append(d)
                        self.config()
                        self.home(m)

                    h.addWidget(
                        button(d[-2:], mark, "primary" if d in dates else "tool", d)
                    )

            def add(goal):
                n = ask("Nova meta" if goal else "Novo hábito", "Nome").strip()
                key = "goals" if goal else "habits"
                if not n or n in self.cfg[key]:
                    return
                if goal:
                    total, ok = QInputDialog.getInt(
                        self, "Objetivo", "Quantidade desejada", 10, 1, 1000000
                    )
                    if not ok:
                        return
                self.cfg[key][n] = [0, total] if goal else []
                self.config()
                self.home(m)

            l.addWidget(
                button("Adicionar hábito", lambda: add(False), "primary"),
                0,
                Qt.AlignLeft,
            )
            section("Minhas metas")
            for n, (v, total) in self.cfg["goals"].items():
                h = line()
                h.addWidget(label(n), 1)
                h.addWidget(label(f"{v} / {total}"))

                def adjust(n=n, v=v, total=total):
                    x, ok = QInputDialog.getInt(self, n, "Progresso", v, 0, total)
                    if ok:
                        self.cfg["goals"][n] = [x, total]
                        self.config()
                        self.home(m)

                h.addWidget(control("pencil", "Atualizar", adjust))
            l.addWidget(
                button("Adicionar meta", lambda: add(True), "primary"), 0, Qt.AlignLeft
            )
        elif m == "Cápsulas":
            l.addWidget(label("Cápsulas do tempo", "hero"))
            l.addWidget(
                label(
                    "Cartas para abrir em uma data futura. A data usa o relógio deste computador.",
                    "muted",
                )
            )

            def letter():
                d = QDialog(self)
                d.setWindowTitle("Carta para o futuro")
                d.resize(510, 430)
                v = box(d, True, 20)
                dt = QDateEdit(QDate.currentDate().addYears(1))
                dt.setMinimumDate(QDate.currentDate().addDays(1))
                dt.setCalendarPopup(True)
                v.addWidget(dt)
                body = QPlainTextEdit()
                v.addWidget(body)
                v.addWidget(button("Guardar carta", d.accept, "primary"))
                if d.exec() and body.toPlainText().strip():
                    k = "c" + uid()
                    self.store.put(k, body.toPlainText())
                    self.cfg.setdefault("letters", {})[k] = dt.date().toString(
                        Qt.ISODate
                    )
                    self.config()
                    self.home(m)

            l.addWidget(
                button("Escrever uma carta", letter, "primary"), 0, Qt.AlignLeft
            )
            for k, d in self.cfg.get("letters", {}).items():
                ready = d <= today.isoformat()
                b = control(
                    "envelope-open" if ready else "lock",
                    d,
                    lambda k=k: self.readtext("Carta para você", self.store.get(k)),
                    "nav",
                    "  "
                    + ("Abrir carta  ·  " if ready else "Abre em  ")
                    + date.fromisoformat(d).strftime("%d/%m/%Y"),
                )
                b.setEnabled(ready)
                l.addWidget(b)
        l.addStretch()

    def readtext(self, title, t):
        d = QDialog(self)
        d.setWindowTitle(title)
        d.resize(600, 480)
        l = box(d, True, 20)
        w = QPlainTextEdit()
        w.setPlainText(t)
        w.setReadOnly(True)
        l.addWidget(w)
        d.exec()

    def choose(self, item):
        k = item.data(Qt.UserRole)
        if k:
            self.goto(k)

    def goto(self, k):
        self.escapeMode()
        if self.rec:
            self.record()
        self.save()
        self.filter = {}
        self.mode = k
        self.calendar.setVisible(k == "Calendário")
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.navigation()
        if not self.layoutmode(k):
            self.refresh()
        else:
            self.current = None

    def addbook(self):
        b = ask("Novo diário", "Nome").strip()
        if not b or b in self.cfg["books"]:
            return
        c = QColorDialog.getColor(QColor("#168fe6"), self, "Cor do diário")
        if c.isValid():
            self.cfg["books"][b] = c.name()
            self.config()
            self.goto("@" + b)

    def config(self):
        self.store.put("cfg", self.cfg)

    def new(self):
        if self.rec:
            self.record()
        if self.reader:
            self.reading()
        self.save()
        self.filter = {}
        self.layoutmode("Tudo")
        d = QDateTime.currentDateTime()
        if self.mode == "Calendário":
            d.setDate(self.calendar.selectedDate())
        b = (
            self.mode[1:]
            if self.mode.startswith("@")
            else self.book.currentText() or "Pessoal"
        )
        k = "e" + uid()
        r = dict(
            title="",
            text="",
            html="",
            tags="",
            place="",
            book=b,
            dt=d.toString(Qt.ISODateWithMs),
            star=False,
            trash=False,
            media=[],
        )
        self.store.put(k, r)
        self.rows[k] = r
        if self.mode not in ["Hoje", "Calendário"] and not self.mode.startswith("@"):
            self.mode = "Tudo"
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.navigation()
        self.refresh(target=k)
        self.title.setFocus()

    def changed(self, *_):
        if self.loading or not self.current:
            return
        self.dirty = True
        self.status.setText("Editando…")
        self.timer.start(500)

    def save(self):
        if not self.dirty or not self.current or self.loading:
            return
        self.timer.stop()
        k = self.current
        r = self.rows[k].copy()
        if (r["text"] or r["title"]) and (
            k not in self.rev or (datetime.now() - self.lastrev).total_seconds() > 120
        ):
            h = self.store.get("v" + k, [])
            self.store.put(
                "v" + k, [(datetime.now().strftime("%d/%m/%Y %H:%M:%S"), r)] + h[:19]
            )
            self.lastrev = datetime.now()
            self.rev.add(k)
        r.update(
            title=self.title.text(),
            text=self.body.toPlainText(),
            html=self.body.toHtml(),
            tags=self.tags.text(),
            place=self.place.text(),
            book=self.book.currentText(),
            dt=self.when.dateTime().toString(Qt.ISODateWithMs),
        )
        self.store.put(k, r)
        self.rows[k] = r
        self.dirty = False
        self.count()
        for i in range(self.list.count()):
            a = self.list.item(i)
            if a.data(Qt.UserRole) == k:
                self.card(a, r)
                break

    def count(self):
        r = self.rows[self.current]
        self.status.setText(
            f"Salvo neste computador        ·        {len(r['text'].split())} palavras     •     {len(r['text'])} caracteres   ·   {max(1, math.ceil(len(r['text'].split()) / 200))} min de leitura"
        )

    def card(self, a, r):
        dt = QDateTime.fromString(r["dt"], Qt.ISODate)
        title = r["title"].strip() or excerpt(r).strip().split("\n")[0] or "Sem título"
        a.setText(
            ("★  " if r["star"] else "")
            + title[:32]
            + "\n"
            + loc.toString(dt, "dd MMM yyyy  ·  HH:mm")
            + ("   ▧" if r["media"] else "")
            + "\n"
            + (excerpt(r).replace("\n", " ")[:35] or r["book"])
        )
        a.setToolTip("" if self.hidden else title[:100])

    def refresh(self, *_, target=None):
        if self.rec:
            self.record()
        self.save()
        m = self.mode
        q = norm(self.search.text())
        self.head.setText("Linha do tempo" if m == "Tudo" else m.lstrip("@"))
        self.list.blockSignals(True)
        self.list.clear()
        idx = 0
        days = set()
        today = date.today()
        for k, r in sorted(
            sorted(
                self.rows.items(),
                key=lambda pair: pair[1]["dt"],
                reverse=not self.order,
            ),
            key=lambda p: not p[1].get("pin"),
        ):
            d = date.fromisoformat(r["dt"][:10])
            if not r["trash"]:
                days.add(d)
            if (
                (m == "Lixeira") != r["trash"]
                or (m == "Hoje" and d != today)
                or (m == "Favoritos" and not r["star"])
                or (m == "Anexos" and not r["media"])
                or (m == "Calendário" and d != self.calendar.selectedDate().toPython())
                or (
                    m == "Neste dia"
                    and (d >= today or (d.month, d.day) != (today.month, today.day))
                )
                or (m.startswith("@") and r["book"] != m[1:])
            ):
                continue
            if not self.passes(r):
                continue
            if q and q.lstrip("#") not in norm(
                r["tags"]
                if q.startswith("#")
                else " ".join(r[x] for x in ("title", "text", "tags", "place", "book"))
            ):
                continue
            a = QListWidgetItem()
            a.setData(Qt.UserRole, k)
            self.card(a, r)
            self.list.addItem(a)
            if k == (target or self.current):
                idx = self.list.count() - 1
        streak = 0
        while today - timedelta(days=streak) in days:
            streak += 1
        self.stats.setText(
            str(self.list.count())
            + (" registro" if self.list.count() == 1 else " registros")
            + "   •   "
            + str(streak)
            + (" dia de escrita" if streak == 1 else " dias seguidos")
        )
        self.calendar.setDateTextFormat(QDate(), QTextCharFormat())
        f = QTextCharFormat()
        f.setForeground(QColor("#108dea"))
        f.setFontWeight(700)
        if m == "Calendário":
            for d in days:
                self.calendar.setDateTextFormat(QDate(d), f)
        self.list.setCurrentRow(idx)
        self.list.blockSignals(False)
        self.select(self.list.currentItem())

    def select(self, item, *_):
        self.save()
        if self.rec:
            self.record()
        self.rev.clear()
        self.current = item.data(Qt.UserRole) if item else None
        self.stack.setCurrentIndex(int(bool(item)))
        for w in [self.book, self.star, self.more, self.mood]:
            w.setVisible(bool(item))
        if not item:
            return
        self.loading = True
        r = self.rows[self.current]
        self.book.setCurrentText(r["book"])
        self.title.setText(r["title"])
        self.tags.setText(r["tags"])
        self.place.setText(r["place"])
        self.when.setDateTime(QDateTime.fromString(r["dt"], Qt.ISODate))
        self.body.setHtml(r["html"])
        self.updateMarkers(r)
        self.mood.setToolTip(r.get("mood") or "Registrar humor")
        self.showmedia()
        self.count()
        self.loading = False
        self.timer.stop()

    def favorite(self):
        self.save()
        r = self.rows[self.current]
        r["star"] = not r["star"]
        self.store.put(self.current, r)
        self.refresh()

    def trash(self):
        self.save()
        r = self.rows[self.current]
        r["trash"] = not r["trash"]
        self.store.put(self.current, r)
        self.refresh()

    def focusmode(self):
        if self.reader:
            self.reading()
            return
        if self.hubmode:
            return
        v = self.side.isHidden()
        self.side.setVisible(v)
        self.mid.setVisible(v)

    def files(self):
        for p in QFileDialog.getOpenFileNames(self, "Anexar arquivos")[0]:
            self.attach(Path(p))

    def attach(self, p):
        if p.stat().st_size > 128 * 1024**2:
            return warn("Limite de 128 MB por arquivo.")
        self.addmedia(p.name, p.read_bytes())

    def addmedia(self, name, data):
        self.save()
        k = "m" + uid()
        self.store.put(k, data)
        r = self.rows[self.current]
        r["media"].append([k, name])
        self.store.put(self.current, r)
        self.showmedia()
        self.list.viewport().update()
        if isphoto(name):
            self.insertpic(k)

    def showmedia(self):
        self.media.clear()
        lst = self.rows[self.current]["media"]
        self.media.setVisible(bool(lst))
        for k, n in lst:
            a = QListWidgetItem(n[:15])
            a.setToolTip(n + " • Clique duas vezes para visualizar ou exportar")
            a.setData(Qt.UserRole, (k, n))
            if isphoto(n):
                a.setIcon(QIcon(self.thumb(k)))
            else:
                a.setIcon(
                    ico("file-pdf" if n.lower().endswith(".pdf") else "file", size=32)
                )
            self.media.addItem(a)

    def feeling(self):
        m = Popup(self)
        for i, t in enumerate(moods + ["Sem humor"]):
            m.addAction(
                ico(faces[i]),
                t,
                lambda checked=False, v=t: self.flag("mood", v if v in moods else ""),
            )
        m.exec(QCursor.pos())

    def flag(self, key, v):
        self.save()
        r = self.rows[self.current]
        r[key] = v
        self.store.put(self.current, r)
        self.refresh()

    def formatting(self):
        m = Popup(self)
        cur = self.body.textCursor()

        def color(bg):
            c = QColorDialog.getColor(QColor("#fff098" if bg else accent), self)
            if c.isValid():
                (self.body.setTextBackgroundColor if bg else self.body.setTextColor)(c)

        def face():
            f, ok = QFontDialog.getFont(self.body.currentFont(), self)
            if ok:
                self.body.setCurrentFont(f)

        def table():
            n, ok = QInputDialog.getInt(self, "Tabela", "Linhas", 3, 1, 80)
            if ok:
                b, ok = QInputDialog.getInt(self, "Tabela", "Colunas", 3, 1, 12)
                if ok:
                    fmt = QTextTableFormat()
                    fmt.setCellPadding(6)
                    fmt.setBorder(0.5)
                    fmt.setBorderBrush(QColor("#90abc5"))
                    cur.insertTable(n, b, fmt)

        def quote():
            f = cur.blockFormat()
            f.setLeftMargin(0 if f.leftMargin() else 26)
            cur.setBlockFormat(f)
            self.body.setFontItalic(bool(f.leftMargin()))

        def strike():
            f = QTextCharFormat()
            f.setFontStrikeOut(not self.body.currentCharFormat().fontStrikeOut())
            self.body.mergeCurrentCharFormat(f)

        for t, fn in [
            ("Fonte e tamanho", face),
            ("Cor do texto", lambda: color(False)),
            ("Marca-texto", lambda: color(True)),
            ("Tachado", strike),
            ("Citação", quote),
            ("Inserir tabela", table),
            (
                "Inserir Markdown",
                lambda: cur.insertMarkdown(
                    QInputDialog.getMultiLineText(self, "Markdown", "Texto")[0]
                ),
            ),
            (
                "Remover formatação",
                lambda: self.body.setCurrentCharFormat(QTextCharFormat()),
            ),
            (
                "Verificação ortográfica • português",
                lambda: self.spelling(not self.cfg.get("spell")),
            ),
        ]:
            a = m.addAction(t, fn)
            if t.startswith("Verificação"):
                a.setCheckable(True)
                a.setChecked(bool(self.cfg.get("spell")))
        m.exec(QCursor.pos())

    def spelling(self, on):
        if on and not Spell.words:
            with gzip.open(assets / "pt.json.gz", "rt", encoding="utf8") as f:
                Spell.words = set(json.load(f))
        self.spell.words = Spell.words if on else None
        self.spell.rehighlight()
        self.cfg["spell"] = on
        self.config()

    def emojis(self):
        d = QDialog(self)
        d.setWindowTitle("Emojis")
        l = QGridLayout(d)
        for i, ch in enumerate(
            "😀😁🥰😂🙂😉😎😌😔😢😡🥳🤩😴🤔🙏👏👍💙💚💛💜🌸🌿🌞🌙⭐🔥🌈🌊🍃🐾🎯🎁🎉📷🚀🏡🍀☕"
        ):
            b = button(ch, lambda c=ch: (self.body.insertPlainText(c), d.accept()))
            b.setStyleSheet(
                "font:22px 'Apple Color Emoji'" if MAC else "font:22px 'Segoe UI Emoji'"
            )
            l.addWidget(b, i // 8, i % 8)
        d.exec()

    def history(self):
        self.save()
        k = self.current
        h = self.store.get("v" + k, [])
        if not h:
            return warn("Ainda não há versões anteriores desta entrada.")
        d = QDialog(self)
        d.setWindowTitle("Histórico • últimas 20 versões")
        d.resize(620, 500)
        l = box(d, True, 18)
        choices = QComboBox()
        choices.addItems([t for t, r in h])
        l.addWidget(choices)
        preview = QPlainTextEdit()
        preview.setReadOnly(True)
        l.addWidget(preview)

        def show(i):
            r = h[i][1]
            preview.setPlainText(r["title"] + "\n\n" + r["text"])

        choices.currentIndexChanged.connect(show)
        show(0)
        l.addWidget(button("Restaurar título e texto", d.accept, "primary"))
        if d.exec():
            r = h[choices.currentIndex()][1]
            self.rev.discard(k)
            self.title.setText(r["title"])
            self.body.setHtml(r["html"])
            self.save()

    def photo(self, im):
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        im.save(buf, "PNG")
        self.addmedia("Imagem.png", bytes(buf.data()))

    def insertpic(self, k):
        im = QImage.fromData(self.store.get(k, raw=True))
        if im.isNull():
            return
        f = QTextImageFormat()
        f.setName("day:" + k)
        f.setWidth(min(im.width(), max(240, self.body.viewport().width() - 45)))
        self.body.textCursor().insertImage(f)
        self.save()

    def draw(self):
        d = QDialog(self)
        d.setWindowTitle("Desenho")
        l = box(d, True, 12)
        c = Ink()
        l.addWidget(c)
        h = QHBoxLayout()
        l.addLayout(h)

        def choose():
            color = QColorDialog.getColor(c.pen, d)
            if color.isValid():
                c.pen = color

        def undo():
            if c.history:
                c.im = c.history.pop()
                c.update()

        h.addWidget(control("palette", "Cor", choose))
        h.addWidget(
            control("eraser", "Borracha", lambda: setattr(c, "pen", QColor("white")))
        )
        h.addWidget(control("arrow-u-up-left", "Desfazer", undo))
        s = QSlider(Qt.Horizontal)
        s.setRange(1, 32)
        s.setValue(4)
        s.valueChanged.connect(lambda v: setattr(c, "widthpen", v))
        h.addWidget(s)
        h.addWidget(button("Anexar", d.accept, "primary"))
        if d.exec():
            self.photo(c.im)

    def record(self):
        if not self.rec:
            if MAC:
                permission = QMicrophonePermission()
                state = app.checkPermission(permission)
                if state == Qt.PermissionStatus.Undetermined:
                    key = self.current

                    def granted(result):
                        if result.status() != Qt.PermissionStatus.Granted:
                            warn(
                                "Autorize o microfone em Ajustes do Sistema → Privacidade e Segurança."
                            )
                        elif (
                            self.isVisible()
                            and key == self.current
                            and not self.reader
                            and not self.rec
                        ):
                            self.record()

                    app.requestPermission(permission, self, granted)
                    return
                if state != Qt.PermissionStatus.Granted:
                    return warn(
                        "Autorize o microfone em Ajustes do Sistema → Privacidade e Segurança."
                    )
            device = QMediaDevices.defaultAudioInput()
            if device.isNull():
                return warn("Microfone indisponível.")
            fmt = QAudioFormat()
            fmt.setSampleFormat(QAudioFormat.Int16)
            fmt.setChannelCount(1)
            fmt.setSampleRate(44100)
            if not device.isFormatSupported(fmt):
                fmt.setSampleRate(48000)
            if not device.isFormatSupported(fmt):
                return warn("O dispositivo não aceita áudio mono de 16 bits.")
            self.audio = QAudioSource(device, fmt, self)
            self.raw = bytearray()
            self.io = self.audio.start()
            if self.io is None:
                return warn("Verifique a permissão do microfone.")
            self.rec = True
            self.mic.setIcon(ico("stop-circle", "#e84963"))
            self.mic.setToolTip("Parar gravação")
            self.levels = []

            def read():
                if not self.rec:
                    return
                z = bytes(self.io.readAll())
                self.raw.extend(z)
                if len(z) > 1:
                    peak = max(map(abs, memoryview(z[: len(z) // 2 * 2]).cast("h")))
                    self.levels = (self.levels + ["▁▂▃▄▅▆▇█"[min(7, peak // 2500)]])[
                        -30:
                    ]
                    self.status.setText(
                        f"Gravando   {len(self.raw) // (2 * fmt.sampleRate())} s    "
                        + "".join(self.levels)
                    )
                if len(self.raw) > 120 * 1024**2:
                    QTimer.singleShot(0, self.stoprec)

            self.io.readyRead.connect(read)
        else:
            self.stoprec()

    def stoprec(self):
        if not self.rec:
            return
        self.rec = None
        self.audio.stop()
        self.audio.deleteLater()
        self.mic.setIcon(ico("microphone"))
        self.mic.setToolTip("Gravar áudio")
        out = io.BytesIO()
        with wave.open(out, "wb") as a:
            a.setparams((1, 2, self.audio.format().sampleRate(), 0, "NONE", "NONE"))
            a.writeframes(self.raw)
        if self.raw:
            self.addmedia("Gravação.wav", out.getvalue())
        self.raw = None
        self.count()

    def preview(self, a):
        self.viewer(self.current, *a.data(Qt.UserRole))

    def viewer(self, entry, k, n):
        data = self.store.get(k, raw=True)
        d = QDialog(self)
        d.setWindowTitle(n)
        d.resize(820, 620)
        l = box(d, True, 16)
        h = QHBoxLayout()
        buf = QBuffer(d)
        buf.setData(data)
        buf.open(QIODevice.ReadOnly)
        player = None
        if isphoto(n):
            pm = QPixmap()
            pm.loadFromData(data)
            pm = rounded(pm, max(5, min(pm.width(), pm.height()) // 32))
            sc = QScrollArea()
            sc.setAlignment(Qt.AlignCenter)
            pic = QLabel()
            sc.setWidget(pic)
            l.addWidget(sc, 1)
            slider = QSlider(Qt.Horizontal)
            slider.setRange(5, 250)

            def zoom(v):
                if pm.width():
                    pic.setPixmap(
                        pm.scaledToWidth(
                            min(6000, max(1, pm.width() * v // 100)),
                            Qt.SmoothTransformation,
                        )
                    )
                    pic.adjustSize()

            slider.valueChanged.connect(zoom)
            slider.setValue(
                min(100, 74000 // max(1, pm.width()), 47000 // max(1, pm.height()))
            )
            h.addWidget(slider)
            h.addWidget(
                control(
                    "corners-out",
                    "Tela cheia",
                    lambda: d.showNormal() if d.isFullScreen() else d.showFullScreen(),
                )
            )
            if self.hubmode != "Galeria":
                h.addWidget(
                    button("Inserir no texto", lambda: (self.insertpic(k), d.accept()))
                )
        elif n.lower().endswith(".pdf"):
            pdf = QPdfDocument(d)
            pdf.load(buf)
            view = QPdfView()
            view.setDocument(pdf)
            view.setPageMode(QPdfView.PageMode.MultiPage)
            view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
            l.addWidget(view, 1)
        elif n.lower().endswith(
            (
                ".wav",
                ".mp3",
                ".mp4",
                ".mov",
                ".ogg",
                ".flac",
                ".m4a",
                ".webm",
                ".mkv",
                ".avi",
            )
        ):
            player = QMediaPlayer(d)
            sound = QAudioOutput(d)
            player.setAudioOutput(sound)
            video = QVideoWidget()
            l.addWidget(video, 1)
            player.setVideoOutput(video)
            h.addWidget(
                control(
                    "play",
                    "Tocar ou pausar",
                    lambda: player.pause() if player.isPlaying() else player.play(),
                )
            )
            pos = QSlider(Qt.Horizontal)
            h.addWidget(pos, 1)
            pos.sliderMoved.connect(player.setPosition)
            player.positionChanged.connect(pos.setValue)
            player.durationChanged.connect(pos.setMaximum)
            player.errorOccurred.connect(lambda *a: warn(player.errorString()))
            player.setSourceDevice(buf, QUrl("day:" + n))
        else:
            l.addWidget(label(n))

        def export():
            p = QFileDialog.getSaveFileName(
                d, "Salvar cópia sem criptografia", Path(n).name
            )[0]
            if p and Path(p).resolve() != dbpath.resolve():
                Path(p).write_bytes(data)

        def remove():
            if (
                QMessageBox.question(
                    d,
                    "Remover",
                    "Excluir este anexo da entrada?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                != QMessageBox.Yes
            ):
                return
            self.save()
            r = self.rows[entry]
            if "day:" + k in r["html"]:
                return warn("Remova a imagem do texto primeiro.")
            r["media"].remove([k, n])
            self.store.put(entry, r)
            self.showmedia()
            self.list.viewport().update()
            d.accept()

        if self.hubmode == "Galeria":
            h.addWidget(button("Abrir entrada", lambda: (d.accept(), self.jump(entry))))
        else:
            h.addWidget(control("trash", "Remover", remove))
        h.addWidget(button("Salvar cópia", export, "primary"))
        l.addLayout(h)
        d.exec()
        if player:
            player.stop()
        d.deleteLater()

    def actions(self):
        self.save()
        r = self.rows[self.current]
        m = Popup(self)
        m.addAction(
            ico("push-pin"),
            "Desafixar" if r.get("pin") else "Fixar entrada",
            lambda: self.flag("pin", not r.get("pin")),
        )
        m.addAction(
            ico("clock-counter-clockwise"), "Histórico de versões", self.history
        )
        m.addAction("Restaurar" if r["trash"] else "Mover para a lixeira", self.trash)
        m.addAction(
            "Pergunta do dia",
            lambda: self.body.append(
                [
                    "O que fez você sorrir hoje?",
                    "O que você quer guardar deste dia?",
                    "Que detalhe mudou sua rotina?",
                    "O que você aprendeu hoje?",
                    "O que merece mais tempo?",
                    "Que lugar marcou seu dia?",
                    "Por que você sente gratidão?",
                ][date.today().weekday()]
            ),
        )
        m.addAction("Salvar texto como modelo", self.template)
        sub = m.addMenu("Inserir modelo")
        for n, t in {
            "Reflexão": "O que aconteceu?\n\nComo me senti?\n\nO que levo para amanhã?\n",
            "Gratidão": "Hoje agradeço por…\n1. \n2. \n3. ",
            **self.cfg["templates"],
        }.items():
            sub.addAction(n, lambda checked=False, s=t: self.body.insertPlainText(s))
        for ext in ["pdf", "txt", "md", "json"]:
            m.addAction(
                "Exportar texto • " + ext.upper(),
                lambda checked=False, x=ext: self.export(x),
            )
        m.exec(QCursor.pos())

    def template(self):
        n = ask("Salvar modelo", "Nome")
        if n:
            self.cfg["templates"][n] = self.body.toPlainText()
            self.config()

    def export(self, ext):
        self.save()
        r = self.rows[self.current]
        p = QFileDialog.getSaveFileName(
            self, "Exportar sem criptografia", "Registro." + ext, "*." + ext
        )[0]
        if not p or Path(p).resolve() == dbpath.resolve():
            return
        if ext == "pdf":
            printer = QPrinter(QPrinter.HighResolution)
            printer.setOutputFormat(QPrinter.PdfFormat)
            printer.setOutputFileName(p)
            doc = self.body.document().clone()
            cursor = QTextCursor(doc)
            cursor.insertText(r["title"] + "\n" + r["dt"] + "\n\n")
            doc.print_(printer)
        else:
            Path(p).write_text(
                json.dumps(r, ensure_ascii=False, indent=2)
                if ext == "json"
                else ("# " if ext == "md" else "")
                + r["title"]
                + "\n"
                + r["dt"]
                + "\n\n"
                + r["text"]
                + "\n\n"
                + r["tags"]
                + " • "
                + r["place"],
                encoding="utf8",
            )

    def setupChrome(self):
        if not MAC:
            self.setWindowFlag(Qt.FramelessWindowHint)
        rootPanel = QWidget()
        rootPanel.setObjectName("shell")
        self.setCentralWidget(rootPanel)
        v = box(rootPanel, True, 1, 0)
        self.header = Header(self)
        v.addWidget(self.header)
        v.addWidget(self.split, 1)
        self.grips = (
            []
            if MAC
            else [
                Grip(self, e, c)
                for e, c in [
                    (Qt.LeftEdge, Qt.SizeHorCursor),
                    (Qt.RightEdge, Qt.SizeHorCursor),
                    (Qt.TopEdge, Qt.SizeVerCursor),
                    (Qt.BottomEdge, Qt.SizeVerCursor),
                    (Qt.LeftEdge | Qt.TopEdge, Qt.SizeFDiagCursor),
                    (Qt.RightEdge | Qt.TopEdge, Qt.SizeBDiagCursor),
                    (Qt.LeftEdge | Qt.BottomEdge, Qt.SizeBDiagCursor),
                    (Qt.RightEdge | Qt.BottomEdge, Qt.SizeFDiagCursor),
                ]
            ]
        )
        self.hourly = QTimer(self)
        self.hourly.setInterval(30000)
        self.hourly.timeout.connect(self.timecheck)
        self.hourly.start()
        self.flash = label("", "notice")
        self.flash.setParent(self)
        self.flash.hide()
        self.flashTimer = QTimer(self)
        self.flashTimer.setSingleShot(True)
        self.flashTimer.timeout.connect(self.flash.hide)
        self.compact = False
        self.reader = False
        self.prefs = None
        self.cfg.setdefault("theme", "Preto")
        self.lasttime = (date.today(), datetime.now().hour)
        QShortcut(QKeySequence("Ctrl+R"), self, activated=self.reading)
        QShortcut(QKeySequence("Ctrl+\\"), self, activated=self.collapse)
        QShortcut(QKeySequence("Escape"), self, activated=self.escapeMode)

    def showEvent(self, e):
        super().showEvent(e)
        if sys.platform == "win32" and not test:
            attr = ctypes.c_int(2)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(int(self.winId())), 33, ctypes.byref(attr), 4
            )

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not hasattr(self, "grips"):
            return
        w, h = self.width(), self.height()
        for g, r in zip(
            self.grips,
            [
                (0, 8, 5, h - 16),
                (w - 5, 8, 5, h - 16),
                (8, 0, w - 16, 5),
                (8, h - 5, w - 16, 5),
                (0, 0, 8, 8),
                (w - 8, 0, 8, 8),
                (0, h - 8, 8, 8),
                (w - 8, h - 8, 8, 8),
            ],
        ):
            g.setGeometry(*r)
            g.setVisible(not self.isMaximized())
            g.raise_()
        if getattr(self, "reader", False):
            self.pageWidth()

    def notify(self, t):
        self.flash.setText(t)
        self.flash.adjustSize()
        self.flash.move(
            (self.width() - self.flash.width()) // 2,
            self.height() - self.flash.height() - 32,
        )
        self.flash.show()
        self.flash.raise_()
        self.flashTimer.start(2200)

    def pageWidth(self):
        margin = max(24, (self.width() - 760) // 2) if self.reader else 28
        self.right.layout().setContentsMargins(margin, 28, margin, 28)

    def reading(self):
        if self.hubmode or not self.current:
            self.notify("Abra uma entrada para ler.")
            return
        self.save()
        self.stoprec()
        self.reader = not self.reader
        if self.reader:
            self.restoreFocus = self.side.isHidden()
        for widget in [
            self.strip,
            self.mic,
            self.more,
            self.star,
            self.mood,
            self.book,
            self.when,
            self.chips,
            self.place,
            self.media,
            self.status,
        ]:
            widget.setVisible(not self.reader)
        self.strip.setVisible(not self.reader)
        self.body.setReadOnly(self.reader)
        self.title.setReadOnly(self.reader)
        self.side.setVisible(not self.reader and not self.restoreFocus)
        self.mid.setVisible(not self.reader and not self.restoreFocus)
        self.pageWidth()
        self.readHint.setVisible(self.reader)
        if self.reader:
            self.bubble.hide()
            self.body.setFocus()
        else:
            self.showmedia()
            self.count()

    def escapeMode(self):
        if self.reader:
            self.reading()
        elif self.side.isHidden():
            self.focusmode()

    def collapse(self):
        self.escapeMode()
        self.save()
        self.setCompact(not self.compact)
        self.cfg["compact"] = self.compact
        self.config()

    def setCompact(self, state):
        self.compact = state
        self.side.setMinimumWidth(0)
        self.side.setMaximumWidth(76 if state else 16777215)
        self.side.setMinimumWidth(76 if state else 190)
        self.logoText.setVisible(not state)
        self.logo.setFixedWidth(40 if state else 36)
        self.side.layout().setContentsMargins(
            *((10, 14, 10, 14) if state else (14, 14, 14, 14))
        )
        for b in self.side.findChildren(QPushButton):
            if not b.property("fulltext"):
                b.setProperty("fulltext", b.text())
                b.setToolTip(b.text().strip() + "  " + b.toolTip())
            b.setText("" if state else b.property("fulltext"))
            b.setStyleSheet(
                "QPushButton{padding:9px 0;text-align:center}" if state else ""
            )
        old = self.book.currentText()
        self.navigation()
        self.loading = True
        self.book.setCurrentText(old)
        self.loading = False
        a = 76 if state else 218
        self.split.setSizes(
            [a, 0, 0, self.width() - a]
            if self.hubmode
            else [a, 333, max(400, self.width() - a - 333), 0]
        )

    def timecheck(self):
        if self.isHidden():
            return
        now = (date.today(), datetime.now().hour)
        if now == self.lasttime:
            return
        self.lasttime = now
        if effective(self.cfg["theme"]) != self.active:
            self.applyTheme(self.cfg["theme"])
        elif self.hubmode == "Início":
            self.home("Início")

    def themeMenu(self):
        m = Popup(self)
        for t in THEMES:
            a = m.addAction(t)
            a.setCheckable(True)
            a.setChecked(t == self.cfg["theme"])
            a.triggered.connect(lambda _, n=t: self.applyTheme(n))
        m.exec(self.header.mapToGlobal(QPoint(self.header.width() - 310, 38)))

    def applyTheme(self, t):
        self.save()
        self.cfg["theme"] = t
        self.loading = True
        self.theme()
        self.loading = False
        self.config()
        old = self.book.currentText()
        self.navigation()
        self.loading = True
        self.book.setCurrentText(old)
        self.loading = False
        if self.hubmode:
            self.home(self.hubmode)
        elif self.current:
            r = self.rows[self.current]
            self.updateMarkers(r)
        self.list.viewport().update()
        self.notify("Tema " + t.lower())

    def updateMarkers(self, r):
        self.star.setIcon(
            ico("star-fill", accent if self.black else "#efa924")
            if r["star"]
            else ico("star")
        )
        self.mood.setIcon(
            ico(faces[moods.index(r["mood"]) if r.get("mood") in moods else 5])
        )

    def options(self):
        self.save()
        d = QDialog(self)
        self.prefs = d
        d.setWindowTitle("Preferências • Day Copy")
        d.resize(715, 478)
        l = box(d, False, 18, 22)
        nav = QListWidget()
        nav.setFixedWidth(185)
        l.addWidget(nav)
        pages = QStackedWidget()
        l.addWidget(pages, 1)

        def page(g, title):
            nav.addItem(QListWidgetItem(ico(g), "  " + title))
            p = QWidget()
            v = box(p, True, 4, 8)
            v.setAlignment(Qt.AlignTop)
            v.addWidget(label(title, "brand"))
            pages.addWidget(p)
            return v

        def action(v, g, t, fn):
            def run():
                d.accept()
                fn()

            v.addWidget(control(g, t, run, "nav", "  " + t))

        v = page("palette", "Aparência")
        v.addWidget(label("Tema", "section"))
        group = QButtonGroup(d)
        for t in THEMES:
            b = QRadioButton(t)
            group.addButton(b)
            b.setChecked(t == self.cfg["theme"])
            v.addWidget(b)
            b.clicked.connect(lambda _, t=t: self.applyTheme(t))
        v.addWidget(
            label("Automático usa Claro das 7h às 19h e Grafite à noite.", "muted")
        )
        v.addWidget(label("O tema Preto mantém o azul padrão.", "muted"))
        action(v, "text-aa", "Fonte, tamanho e cor de destaque", self.appearance)
        action(
            v,
            "columns",
            "Expandir barra lateral" if self.compact else "Recolher barra lateral",
            self.collapse,
        )
        v = page("lock", "Privacidade")
        action(v, "key", "Alterar senha", self.password)
        action(v, "clock", "Bloqueio automático", self.timeout)
        action(
            v,
            "eye-slash",
            "Mostrar prévias" if self.hidden else "Ocultar prévias",
            self.privacy,
        )
        if not private:
            action(v, "lock-key", "Abrir diário privado", self.secret)

        def flag(k, t):
            b = QCheckBox(t)
            b.setChecked(self.cfg.get(k, False))
            v.addWidget(b)

            def switch(on):
                if k == "hello" and on and not hello():
                    b.setChecked(False)
                    warn("Não foi possível confirmar o Windows Hello.")
                    return
                self.cfg[k] = on
                self.config()

            b.clicked.connect(switch)

        flag("mini", "Bloquear ao minimizar")
        if WINDOWS:
            flag("hello", "Windows Hello após bloquear")
        v = page("archive", "Backups")
        for g, t, fn in [
            ("archive", "Criar backup protegido", self.backup),
            ("folder", "Pasta de backup diário", self.backfolder),
            ("shield-check", "Verificar backup", self.verify),
            ("arrow-counter-clockwise", "Restaurar backup", self.restore),
        ]:
            action(v, g, t, fn)
        sub = label("Banco de dados local\n" + str(dbpath), "muted")
        sub.setWordWrap(True)
        v.addWidget(sub)
        v = page("book-open", "Importar e exportar")
        action(v, "download-simple", "Importar textos do Day One", self.importer)
        action(v, "book-open", "Criar livro PDF", self.bookpdf)
        helptext = label(
            "Para exportar uma única entrada, abra o menu de três pontos no editor. Os arquivos exportados ficam sem criptografia.",
            "muted",
        )
        helptext.setWordWrap(True)
        v.addWidget(helptext)
        v = page("info", "Atalhos")
        for t in [
            "Ctrl+N     Nova entrada",
            "Ctrl+S     Salvar",
            "Ctrl+F     Buscar",
            "Ctrl+L     Bloquear",
            "Ctrl+R     Modo de leitura",
            "F11           Escrita sem distrações",
            "Esc           Voltar ao editor",
            "Ctrl+\\     Alternar barra lateral",
        ]:
            v.addWidget(label(t))
        nav.currentRowChanged.connect(pages.setCurrentIndex)
        nav.setCurrentRow(0)
        d.exec()
        self.prefs = None
        d.deleteLater()

    def changeEvent(self, e):
        super().changeEvent(e)
        if (
            e.type() == QEvent.WindowStateChange
            and self.isMinimized()
            and getattr(self, "cfg", {}).get("mini")
        ):
            QTimer.singleShot(10, self.block)

    def privacy(self):
        self.hidden = not self.hidden
        self.refresh()
        if self.hidden and self.hubmode:
            self.goto("Tudo")

    def toggle(self):
        self.applyTheme("Claro" if self.cfg["dark"] else "Grafite")

    def appearance(self):
        d = QDialog(self)
        d.setWindowTitle("Fonte e destaque")
        l = box(d, True, 18)
        l.addWidget(label("Fonte do editor", "section"))
        face = QFontComboBox()
        face.setCurrentFont(QFont(self.cfg.get("face", UI_FONT)))
        l.addWidget(face)
        size = QSpinBox()
        size.setRange(13, 34)
        size.setValue(self.cfg.get("size", 19))
        l.addWidget(size)
        l.addWidget(label("Cor de destaque • Claro e Grafite", "section"))
        h = QHBoxLayout()
        l.addLayout(h)
        g = QButtonGroup(d)
        for c in [
            "#0876d6",
            "#56b3ff",
            "#007f83",
            "#6256da",
            "#bc487f",
            "#bd6419",
            "#456586",
        ]:
            b = QPushButton()
            b.setCheckable(True)
            b.setProperty("color", c)
            b.setFixedSize(38, 38)
            b.setStyleSheet(
                f"QPushButton{{background:{c};border-radius:19px}} QPushButton:checked{{border:4px solid #a3caff}}"
            )
            h.addWidget(b)
            g.addButton(b)
            b.setChecked(c == accent)
        l.addWidget(button("Aplicar", d.accept, "primary"))
        if d.exec():
            self.cfg.update(
                face=face.currentFont().family(),
                size=size.value(),
                accent=g.checkedButton().property("color")
                if g.checkedButton()
                else accent,
            )
            self.config()
            self.theme()
            self.goto(self.mode)

    def secret(self):
        args = [] if getattr(sys, "frozen", False) else [str(Path(__file__).resolve())]
        QProcess.startDetached(sys.executable, args + ["--privado"])

    def password(self):
        if not self.store.valid(ask("Confirmar identidade", "Senha atual", True)):
            return warn("Senha incorreta.")
        p = ask("Nova senha", "Mínimo de seis caracteres", True)
        if len(p) < 6 or p != ask("Confirmação", "Repita a nova senha", True):
            return warn("Confira a nova senha.")
        db = self.store.db
        salt = os.urandom(16)
        new = AESGCM(derive(p, salt))

        def enc(k, b):
            nonce = os.urandom(12)
            return nonce + new.encrypt(nonce, b, k.encode())

        with db:
            for (k,) in db.execute("SELECT id FROM data").fetchall():
                db.execute(
                    "UPDATE data SET value=? WHERE id=?",
                    (enc(k, self.store.get(k, raw=True)), k),
                )
            db.execute(
                "UPDATE info SET salt=?,proof=?", (salt, enc("check", b"DayCopy"))
            )
        self.store.key = new
        self.store.salt = salt
        QMessageBox.information(
            self, "Senha atualizada", "Backups anteriores ainda usam a senha antiga."
        )

    def backfolder(self):
        p = QFileDialog.getExistingDirectory(self, "Escolha uma pasta local")
        if p:
            if p.startswith("\\\\"):
                return warn("Escolha uma unidade local.")
            self.cfg["backup"] = p
            self.config()

    def verify(self):
        p = QFileDialog.getOpenFileName(
            self, "Verificar backup", "", "Day Copy (*.daycopy *.db)"
        )[0]
        if not p:
            return
        pwd = ask("Verificar", "Senha da cópia", True)
        if not pwd:
            return
        try:
            db = sqlite3.connect(Path(p).resolve().as_uri() + "?mode=ro", uri=True)
            try:
                if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError()
                salt, proof = db.execute("SELECT salt,proof FROM info").fetchone()
                key = AESGCM(derive(pwd, salt))
                key.decrypt(proof[:12], proof[12:], b"check")
                for k, v in db.execute("SELECT id,value FROM data"):
                    key.decrypt(v[:12], v[12:], k.encode())
            finally:
                db.close()
        except Exception:
            return warn("Senha incorreta ou falha de integridade.")
        QMessageBox.information(
            self, "Verificação", "Estrutura e registros verificados."
        )

    def importer(self):
        p = QFileDialog.getOpenFileName(
            self, "Exportação JSON do Day One", "", "JSON (*.json)"
        )[0]
        if not p:
            return
        entries = json.loads(Path(p).read_text(encoding="utf-8-sig")).get("entries", [])
        batch = {}
        for x in entries:
            if not isinstance(x.get("text"), str):
                continue
            k = "ei" + hashlib.sha256(str(x.get("uuid") or x).encode()).hexdigest()
            if k in self.rows:
                continue
            try:
                dateval = (
                    datetime.fromisoformat(x["creationDate"].replace("Z", "+00:00"))
                    .astimezone()
                    .replace(tzinfo=None)
                    .isoformat(timespec="seconds")
                )
            except Exception:
                continue
            doc = QTextDocument()
            doc.setPlainText(x["text"])
            batch[k] = dict(
                title="",
                text=x["text"],
                html=doc.toHtml(),
                book="Day One",
                tags=", ".join(map(str, x.get("tags") or [])),
                place=str((x.get("location") or {}).get("placeName", "")),
                dt=dateval,
                star=bool(x.get("starred")),
                trash=False,
                media=[],
            )
        if not batch:
            return warn("Nenhum registro novo compatível.")
        if (
            QMessageBox.question(
                self,
                "Importar",
                f"Adicionar {len(batch)} registros de texto? Anexos não serão importados.",
            )
            != QMessageBox.Yes
        ):
            return
        self.cfg["books"].setdefault("Day One", accent)
        self.config()
        with self.store.db:
            for k, r in batch.items():
                self.store.db.execute(
                    "INSERT INTO data VALUES(?,?)",
                    (k, self.store.pack(k, json.dumps(r).encode())),
                )
        self.rows.update(batch)
        self.filter = {}
        self.goto("@Day One")

    def bookpdf(self):
        n, ok = QInputDialog.getItem(
            self, "Livro em PDF", "Diário", list(self.cfg["books"]), 0, False
        )
        if not ok:
            return
        path = QFileDialog.getSaveFileName(
            self, "Livro sem criptografia", "Meu diário.pdf", "PDF (*.pdf)"
        )[0]
        if not path or Path(path).resolve() == dbpath.resolve():
            return
        doc = QTextDocument()
        doc.setDefaultFont(QFont("Georgia", 12))
        c = QTextCursor(doc)
        c.insertHtml(
            '<br><br><h1 style="color:#1688dc;font-size:36pt">'
            + html.escape(n)
            + "</h1><p>DAY COPY</p>"
        )
        for r in sorted(self.rows.values(), key=lambda r: r["dt"]):
            if r["trash"] or r["book"] != n:
                continue
            f = QTextBlockFormat()
            f.setPageBreakPolicy(QTextFormat.PageBreak_AlwaysBefore)
            c.insertBlock(f)
            c.insertHtml(
                '<p style="color:#1688dc">'
                + html.escape(fmtdate(QDate.fromString(r["dt"][:10], Qt.ISODate)))
                + "</p><h2>"
                + html.escape(r["title"])
                + "</h2>"
            )
            c.insertBlock(QTextBlockFormat())
            c.insertText(r["text"].replace("\ufffc", ""))
            for k, name in r["media"]:
                if isphoto(name):
                    im = QImage.fromData(self.store.get(k, raw=True)).scaled(
                        450, 430, Qt.KeepAspectRatio, Qt.SmoothTransformation
                    )
                    c.insertBlock()
                    c.insertImage(im)
        pr = QPrinter()
        pr.setOutputFormat(QPrinter.PdfFormat)
        pr.setOutputFileName(path)
        doc.print_(pr)

    def timeout(self):
        n, ok = QInputDialog.getInt(
            self, "Bloqueio", "Minutos sem atividade", self.cfg["timeout"], 1, 180
        )
        if ok:
            self.cfg["timeout"] = n
            self.config()
            self.resetidle()

    def backup(self):
        self.save()
        p = QFileDialog.getSaveFileName(
            self,
            "Backup protegido",
            "DayCopy-" + date.today().isoformat() + ".daycopy",
            "Day Copy (*.daycopy)",
        )[0]
        if p:
            self.store.backup(p)
            self.notify("Backup salvo • use a senha atual para restaurar")

    def restore(self):
        if self.rec:
            self.record()
        self.save()
        p = QFileDialog.getOpenFileName(
            self, "Abrir backup", "", "Day Copy (*.daycopy *.db)"
        )[0]
        if not p or Path(p).resolve() == dbpath.resolve():
            return
        pwd = ask("Restaurar", "Senha do backup", True)
        if not pwd:
            return
        tmp = root / (uid() + ".db")
        shutil.copyfile(p, tmp)
        try:
            probe = sqlite3.connect(tmp)
            ok = (
                probe.execute(
                    "SELECT count(*) FROM sqlite_master WHERE type='table' AND name in ('info','data')"
                ).fetchone()[0]
                == 2
            )
            probe.close()
            if not ok:
                raise ValueError()
            probe = sqlite3.connect(tmp)
            try:
                if (
                    probe.execute("SELECT count(*) FROM info").fetchone()[0] != 1
                    or probe.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
                ):
                    raise ValueError()
            finally:
                probe.close()
            other = Store(tmp, pwd)
            for (k,) in other.db.execute("SELECT id FROM data"):
                other.get(k, raw=k.startswith("m"))
            other.db.close()
        except Exception:
            return warn("Senha incorreta ou backup inválido.")
        if (
            QMessageBox.question(
                self,
                "Restaurar",
                "Substituir o diário e fechar? Uma cópia do anterior ficará na pasta de dados.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            tmp.unlink()
            return
        self.store.backup(root / ("anterior-" + uid() + ".daycopy"))
        self.store.db.close()
        os.replace(tmp, dbpath)
        app.quit()

    def resetidle(self):
        self.idle.start(self.cfg["timeout"] * 60000)

    def eventFilter(self, obj, e):
        if e.type() in [
            QEvent.KeyPress,
            QEvent.MouseButtonPress,
            QEvent.Wheel,
            QEvent.MouseMove,
        ]:
            self.resetidle()
        return False

    def block(self):
        if self.isHidden():
            return
        if self.rec:
            self.record()
        self.save()
        self.idle.stop()
        for d in app.topLevelWidgets():
            if d != self and d.isVisible():
                d.close()
        app.setQuitOnLastWindowClosed(False)
        self.hide()
        while not (self.cfg.get("hello") and hello()):
            p = unlock("Desbloquear", "Senha do diário")
            if not p:
                app.quit()
                return
            if self.store.valid(p):
                break
            warn("Senha incorreta")
        self.showNormal()
        app.setQuitOnLastWindowClosed(True)
        self.resetidle()

    def closeEvent(self, e):
        try:
            if self.rec:
                self.record()
            self.save()
        except Exception as ex:
            e.ignore()
            warn(ex)
            return
        e.accept()


def checks():
    s = Store(dbpath, "teste123")
    w = Window(s)
    w.show()
    w.new()
    w.title.setText("Pôr do sol")
    w.body.insertPlainText("Texto confidencial")
    w.tags.setText("mar")
    w.save()
    w.favorite()
    w.search.setText("por do")
    assert w.list.count() == 1
    w.goto("Calendário")
    assert w.current
    w.photo(app.windowIcon().pixmap(128, 128).toImage())
    w.trash()
    assert not w.current
    w.goto("Lixeira")
    w.trash()
    w.goto("Favoritos")
    assert w.current
    w.applyTheme("Claro")
    w.applyTheme("Grafite")
    w.applyTheme("Automático")
    w.applyTheme("Preto")
    assert (
        w.bg == w.tone == "#000000"
        and effective("Automático", 8) == "Claro"
        and effective("Automático", 20) == "Grafite"
    )
    w.collapse()
    w.collapse()
    w.reading()
    assert w.body.isReadOnly()
    w.escapeMode()
    assert not w.body.isReadOnly()
    app.processEvents()
    w.grab().save(str(root.parent / "teste.png"))
    k = w.current
    w.close()
    path = root / "copia.daycopy"
    s.backup(path)
    s.db.close()
    for p in [path, dbpath]:
        s = Store(p, "teste123")
        assert not s.valid("errada")
        r = s.get(k)
        assert r["text"].replace("\ufffc", "") == "Texto confidencial" and s.get(
            r["media"][0][0], raw=True
        ).startswith(b"\x89PNG")
        assert b"Texto confidencial" not in p.read_bytes()
        s.db.close()
    w = Window(Store(dbpath, "teste123"))
    w.show()
    assert w.active == "Preto"
    w.goto("Favoritos")
    assert w.current == k and "day:" in w.body.toHtml()
    for page in ["Início", "Estatísticas", "Hábitos", "Cápsulas", "Galeria", "Tudo"]:
        w.goto(page)
        app.processEvents()
    w.spelling(True)
    w.spelling(False)
    w.close()
    w.store.db.close()
    if WINDOWS:
        from winrt.windows.security.credentials.ui import UserConsentVerifier

        assert UserConsentVerifier is not None
    return "OK"


if __name__ == "__main__":
    if test:
        import traceback

        try:
            result = checks()
        except BaseException:
            result = traceback.format_exc()
        print(result, root) if sys.stdout else None
        Path(
            tempfile.gettempdir(), "DayCopy-test-" + root.parent.name + ".txt"
        ).write_text(result + "\n" + str(root), encoding="utf8")
        sys.exit(0 if result == "OK" else 1)

    def error(t, v, tb):
        warn(
            "A operação falhou. Confira o espaço em disco e tente novamente.\n" + str(v)
        )

    sys.excepthook = error
    store = Store(dbpath)
    win = Window(store)
    win.show()
    app.aboutToQuit.connect(win.save)
    sys.exit(app.exec())
