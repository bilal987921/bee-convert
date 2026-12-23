import base64
import datetime
import json
import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QListWidget,
    QListWidgetItem,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import engines as eng
import pro_tools as pro
from donut_menu import DonutWheelOverlay

APP_VERSION = "3.2.0"

BADGE_COLORS = {
    "MP4": "#4f46e5", "MKV": "#4338ca", "MOV": "#6366f1", "AVI": "#4f46e5", "WEBM": "#4f46e5",
    "MP3": "#0d9488", "WAV": "#0f766e", "M4A": "#14b8a6", "OGG": "#0d9488", "FLAC": "#0f766e", "AAC": "#14b8a6",
    "PDF": "#dc2626", "DOCX": "#2563eb", "TXT": "#475569",
    "PNG": "#9333ea", "JPG": "#a855f7", "WEBP": "#7c3aed", "BMP": "#8b5cf6", "GIF": "#c026d3", "ICO": "#9333ea", "TIFF": "#7c3aed",
    "XLSX": "#16a34a", "CSV": "#15803d", "JSON": "#ca8a04", "YAML": "#ea580c",
    "ZIP": "#0284c7", "VAULT": "#b91c1c", "QR": "#059669",
}

THEMES = {
    "Filee Purple (Default)": {
        "bg": "#16161a", "sidebar": "#1c1c21", "card": "#1f1f26",
        "drop_bg": "#232133", "drop_border": "#3c3959",
        "accent": "#6c63ff", "accent_hover": "#7f78ff", "accent_soft": "#2c2a44", "border": "#2a2a33",
    },
    "Bee Gold (Honey Dark)": {
        "bg": "#161513", "sidebar": "#1d1b18", "card": "#23201c",
        "drop_bg": "#29241b", "drop_border": "#574627",
        "accent": "#eab308", "accent_hover": "#facc15", "accent_soft": "#3a3019", "border": "#332e26",
    },
    "Midnight Blue": {
        "bg": "#0f172a", "sidebar": "#131c31", "card": "#1e293b",
        "drop_bg": "#172540", "drop_border": "#2c4675",
        "accent": "#3b82f6", "accent_hover": "#60a5fa", "accent_soft": "#1e3a5f", "border": "#273449",
    },
    "Emerald Dark": {
        "bg": "#121716", "sidebar": "#171e1c", "card": "#1c2523",
        "drop_bg": "#172924", "drop_border": "#284f44",
        "accent": "#10b981", "accent_hover": "#34d399", "accent_soft": "#1c382f", "border": "#253330",
    },
}


def get_app_data_dir() -> Path:
    base = Path(os.environ.get("APPDATA", Path.home())) / "BeeConvert"
    base.mkdir(parents=True, exist_ok=True)
    return base


# ---------- Background Workers ----------
class BatchConvertWorker(QThread):
    progress = Signal(int, str)
    file_done = Signal(dict)
    finished_all = Signal(int, int)

    def __init__(self, files, target_fmt, quality_mode):
        super().__init__()
        self.files = files
        self.target_fmt = target_fmt
        self.quality_mode = quality_mode

    def run(self):
        ok = fail = 0
        total = len(self.files)
        for i, fp in enumerate(self.files, 1):
            name = os.path.basename(fp)
            self.progress.emit(int(((i - 1) / total) * 100), f"Converting ({i}/{total}): {name}")
            try:
                out = eng.convert_single_file(fp, self.target_fmt, self.quality_mode)
                ok += 1
                self.file_done.emit({
                    "format": self.target_fmt.upper(),
                    "name": os.path.basename(out),
                    "output_path": out,
                    "date": datetime.date.today().isoformat(),
                })
            except Exception as exc:
                fail += 1
                self.progress.emit(int((i / total) * 100), f"Error on {name}: {exc}")
        self.progress.emit(100, "Done!")
        self.finished_all.emit(ok, fail)


class StudioTaskWorker(QThread):
    done = Signal(str, str)
    failed = Signal(str)

    def __init__(self, fn, fmt_badge: str, *args, **kwargs):
        super().__init__()
        self.fn = fn
        self.fmt_badge = fmt_badge
        self.args = args
        self.kwargs = kwargs

    def run(self):
        try:
            out = self.fn(*self.args, **self.kwargs)
            self.done.emit(self.fmt_badge, str(out))
        except Exception as exc:
            self.failed.emit(str(exc))


class DropZone(QFrame):
    files_dropped = Signal(list)

    def __init__(self, title="Drop any file here", subtitle="وێنە • ڤیدیۆ • دەنگ • PDF • Word • PowerPoint • Excel • CSV • JSON"):
        super().__init__()
        self.setAcceptDrops(True)
        self.setObjectName("DropZone")
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(155)

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignCenter)
        layout.setSpacing(6)

        icon = QLabel("⬆")
        icon.setObjectName("DropIcon")
        icon.setAlignment(Qt.AlignCenter)
        icon.setFixedSize(48, 48)

        t_lbl = QLabel(title)
        t_lbl.setObjectName("DropTitle")
        t_lbl.setAlignment(Qt.AlignCenter)

        s_lbl = QLabel(subtitle)
        s_lbl.setObjectName("DropSub")
        s_lbl.setAlignment(Qt.AlignCenter)

        layout.addWidget(icon, alignment=Qt.AlignCenter)
        layout.addWidget(t_lbl)
        layout.addWidget(s_lbl)

    def mousePressEvent(self, event):
        files, _ = QFileDialog.getOpenFileNames(self, "هەڵبژاردنی فایلەکان")
        if files:
            self.files_dropped.emit(files)

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.setProperty("dragging", True)
            self.style().unpolish(self)
            self.style().polish(self)

    def dragLeaveEvent(self, event):
        self.setProperty("dragging", False)
        self.style().unpolish(self)
        self.style().polish(self)

    def dropEvent(self, event: QDropEvent):
        self.setProperty("dragging", False)
        self.style().unpolish(self)
        self.style().polish(self)
        paths = [
            u.toLocalFile()
            for u in event.mimeData().urls()
            if u.isLocalFile() and os.path.isfile(u.toLocalFile()) and not os.path.islink(u.toLocalFile())
        ]
        if paths:
            self.files_dropped.emit(paths)



class CommandPaletteDialog(QDialog):
    def __init__(self, commands: list, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Quick Tool Search (Ctrl+K)")
        self.setFixedSize(520, 400)
        self.commands = commands
        self.selected_action = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        self.search = QLineEdit()
        self.search.setPlaceholderText("🔍  ناوی هەر ئامرازێک بنووسە (وەک: merge, 4k, upscale, aes, qr, hash, exif)...")
        self.search.textChanged.connect(self.filter_list)
        self.search.returnPressed.connect(self.accept_current)
        layout.addWidget(self.search)

        self.list_widget = QListWidget()
        self.list_widget.itemDoubleClicked.connect(self.accept_current)
        layout.addWidget(self.list_widget, 1)

        self.filter_list("")
        self.search.setFocus()

    def filter_list(self, text: str):
        self.list_widget.clear()
        q = text.strip().lower()
        for label, keywords, fn in self.commands:
            if not q or q in label.lower() or q in keywords.lower():
                item = QListWidgetItem(label)
                item.setData(Qt.UserRole, fn)
                self.list_widget.addItem(item)
        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)

    def accept_current(self):
        item = self.list_widget.currentItem()
        if item:
            self.selected_action = item.data(Qt.UserRole)
            self.accept()


# ---------- Main Window ----------
class BeeConvertWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Bee Convert v3.2 — Donut & Pro Suite")
        self.resize(1120, 740)
        self.setMinimumSize(940, 640)

        self.logo_png = eng.resource_path("bee_logo.png")
        if os.path.exists(self.logo_png):
            self.setWindowIcon(QIcon(self.logo_png))

        self.current_theme = "Filee Purple (Default)"
        self.pending_files = []
        self.selected_format = ""
        self.format_buttons = []
        self.img_studio_file = ""
        self.vid_studio_file = ""

        self.history_file = get_app_data_dir() / "history.json"
        self.history = self.load_history()

        self.watch_folder_path = ""
        self.watch_seen = set()
        self.watch_timer = QTimer(self)
        self.watch_timer.timeout.connect(self.check_watch_folder)

        self._build_ui()
        self.apply_theme(self.current_theme)
        self.render_history()

    def _scrollable(self, inner_widget: QWidget) -> QScrollArea:
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setWidget(inner_widget)
        return sc

    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        main = QHBoxLayout(root)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)

        # ---- Sidebar ----
        sb = QFrame()
        sb.setObjectName("Sidebar")
        sb.setFixedWidth(240)
        sbl = QVBoxLayout(sb)
        sbl.setContentsMargins(14, 18, 14, 16)
        sbl.setSpacing(5)

        brand = QHBoxLayout()
        brand.setSpacing(10)
        logo = QLabel()
        logo.setFixedSize(40, 40)
        if os.path.exists(self.logo_png):
            logo.setPixmap(QPixmap(self.logo_png).scaled(38, 38, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            logo.setText("🐝")
        btxt = QVBoxLayout()
        btxt.setSpacing(1)
        t1 = QLabel("Bee Convert")
        t1.setObjectName("BrandTitle")
        t2 = QLabel("Ultimate Pro Suite")
        t2.setObjectName("BrandSub")
        btxt.addWidget(t1)
        btxt.addWidget(t2)
        brand.addWidget(logo)
        brand.addLayout(btxt)
        sbl.addLayout(brand)
        sbl.addSpacing(10)

        self.cmd_btn = QPushButton("🔍  Search Tools... (Ctrl+K)")
        self.cmd_btn.setObjectName("GhostBtn")
        self.cmd_btn.setCursor(Qt.PointingHandCursor)
        self.cmd_btn.clicked.connect(self.open_command_palette)
        sbl.addWidget(self.cmd_btn)
        sbl.addSpacing(6)

        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.open_command_palette)

        self.nav_buttons = []
        nav_items = [
            ("🏠  Home (All-in-One)", 0),
            ("📄  PDF Pro Studio (12)", 1),
            ("🖼  Image & AI Studio", 2),
            ("🎬  Video & Audio Pro", 3),
            ("🧰  Pro IT & Dev Toolkit", 4),
            ("⚡  Quick Presets", 5),
            ("📁  Watch Folders", 6),
            ("🎨  Theme", 7),
            ("🛡  Engines & Security", 8),
        ]
        for label, idx in nav_items:
            btn = QPushButton(label)
            btn.setObjectName("NavBtn")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda checked, i=idx: self.switch_page(i))
            sbl.addWidget(btn)
            self.nav_buttons.append(btn)

        sbl.addStretch()
        ver = QLabel(f"Bee Convert v{APP_VERSION} • 45+ Tools")
        ver.setObjectName("BrandSub")
        sbl.addWidget(ver)

        self.stack = QStackedWidget()
        self.stack.setObjectName("ContentArea")
        self.stack.addWidget(self._page_home())
        self.stack.addWidget(self._scrollable(self._page_pdf_studio()))
        self.stack.addWidget(self._scrollable(self._page_image_studio()))
        self.stack.addWidget(self._scrollable(self._page_video_studio()))
        self.stack.addWidget(self._scrollable(self._page_pro_toolkit()))
        self.stack.addWidget(self._page_presets())
        self.stack.addWidget(self._page_watch())
        self.stack.addWidget(self._page_theme())
        self.stack.addWidget(self._scrollable(self._page_engines_security()))

        main.addWidget(sb)
        main.addWidget(self.stack, 1)
        self.switch_page(0)

    # ---------- PAGE 0: HOME ----------
    def _page_home(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(26, 20, 26, 20)
        layout.setSpacing(12)

        t = QLabel("Home — Universal Converter")
        t.setObjectName("PageTitle")
        layout.addWidget(t)

        self.drop_zone = DropZone()
        self.drop_zone.files_dropped.connect(self.on_files_added)
        layout.addWidget(self.drop_zone)

        self.action_card = QFrame()
        self.action_card.setObjectName("Card")
        ac = QVBoxLayout(self.action_card)
        ac.setContentsMargins(16, 12, 16, 12)
        ac.setSpacing(8)

        row1 = QHBoxLayout()
        self.selected_lbl = QLabel("")
        self.selected_lbl.setObjectName("CardTitle")
        self.quality_combo = QComboBox()
        self.quality_combo.addItems(["Balanced", "High Quality", "Small Size"])
        self.quality_combo.setFixedWidth(130)
        self.convert_btn = QPushButton("Convert Now")
        self.convert_btn.setObjectName("PrimaryBtn")
        self.convert_btn.clicked.connect(self.start_batch_conversion)
        row1.addWidget(self.selected_lbl, 1)
        row1.addWidget(self.quality_combo)
        row1.addWidget(self.convert_btn)
        ac.addLayout(row1)

        self.fmt_row = QHBoxLayout()
        self.fmt_row.setSpacing(6)
        ac.addLayout(self.fmt_row)

        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.setTextVisible(False)
        self.progress_lbl = QLabel("")
        self.progress_lbl.setObjectName("MutedText")
        ac.addWidget(self.progress_bar)
        ac.addWidget(self.progress_lbl)
        self.action_card.hide()
        layout.addWidget(self.action_card)

        hist_hdr = QHBoxLayout()
        hl = QLabel("Recent conversions")
        hl.setObjectName("SectionTitle")
        clr = QPushButton("Clear")
        clr.setObjectName("GhostBtn")
        clr.clicked.connect(self.clear_history)
        hist_hdr.addWidget(hl)
        hist_hdr.addStretch()
        hist_hdr.addWidget(clr)
        layout.addLayout(hist_hdr)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("🔍  Search recent conversions...")
        self.search_input.textChanged.connect(self.render_history)
        layout.addWidget(self.search_input)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        self.history_container = QWidget()
        self.history_layout = QVBoxLayout(self.history_container)
        self.history_layout.setContentsMargins(0, 0, 0, 0)
        self.history_layout.setSpacing(8)
        self.history_layout.addStretch()
        scroll.setWidget(self.history_container)
        layout.addWidget(scroll, 1)
        return page

    # ---------- PAGE 1: PDF PRO STUDIO (12 TOOLS) ----------
    def _page_pdf_studio(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(26, 20, 26, 20)
        layout.setSpacing(12)

        t = QLabel("PDF Pro Studio — 12 Offline Tools")
        t.setObjectName("PageTitle")
        layout.addWidget(t)

        grid = QGridLayout()
        grid.setSpacing(10)
        tools = [
            ("📎  Merge PDFs", "لێکدانی چەند PDFێک و کردنی بە یەک فایل", self.act_pdf_merge),
            ("✂  Split / Extract Pages", "جیاکردنەوەی پەڕە دیاریکراوەکان (وەک 1-3, 5)", self.act_pdf_split),
            ("🗑  Delete Pages", "سڕینەوەی چەند پەڕەیەک لە ناو PDF", self.act_pdf_delete),
            ("🗜  Compress PDF", "بچووککردنەوەی قەبارەی PDF", self.act_pdf_compress),
            ("💧  Watermark PDF", "مۆرکردنی دەق (وەک CONFIDENTIAL) لەسەر هەموو پەڕەکان", self.act_pdf_watermark),
            ("🔢  Add Page Numbers", "دانانی ژمارەی پەڕە (Page 1 of N) لە خوارەوەی هەموو پەڕەکان", self.act_pdf_numbers),
            ("🔄  Rotate PDF", "سوڕاندنی پەڕەکان بە 90° / 180° / 270°", self.act_pdf_rotate),
            ("🔒  Protect PDF", "قوفڵکردنی PDF بە پاسۆرد", self.act_pdf_protect),
            ("🔓  Unlock PDF", "لابردنی پاسۆردی PDF", self.act_pdf_unlock),
            ("🖼  Extract PDF Images", "دەرهێنانی هەموو وێنە ئەسڵییەکانی ناو PDF", self.act_pdf_extract_imgs),
            ("📚  Images → Single PDF", "کۆکردنەوەی چەند وێنەیەک لە یەک PDF دا", self.act_imgs_to_pdf),
            ("📝  PDF → Word (DOCX)", "گۆڕینی PDF بۆ فایلی Word", self.act_pdf_to_docx),
        ]
        for idx, (name, desc, handler) in enumerate(tools):
            card = QFrame()
            card.setObjectName("Card")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 12, 14, 12)
            cl.setSpacing(5)
            l1 = QLabel(name)
            l1.setObjectName("CardTitle")
            l2 = QLabel(desc)
            l2.setObjectName("MutedText")
            l2.setWordWrap(True)
            btn = QPushButton("Run Tool")
            btn.setObjectName("PrimaryBtn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(handler)
            cl.addWidget(l1)
            cl.addWidget(l2, 1)
            cl.addWidget(btn)
            grid.addWidget(card, idx // 3, idx % 3)

        layout.addLayout(grid)
        self.pdf_status = QLabel("ئامادەیە")
        self.pdf_status.setObjectName("MutedText")
        layout.addWidget(self.pdf_status)
        layout.addStretch()
        return page

    # ---------- PAGE 2: IMAGE & AI STUDIO ----------
    def _page_image_studio(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(26, 20, 26, 20)
        layout.setSpacing(12)

        t = QLabel("Image & AI Quality Studio")
        t.setObjectName("PageTitle")
        layout.addWidget(t)

        card = QFrame()
        card.setObjectName("Card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(18, 16, 18, 16)
        cl.setSpacing(10)

        top = QHBoxLayout()
        self.img_file_lbl = QLabel("هیچ وێنەیەک هەڵنەبژێردراوە")
        self.img_file_lbl.setObjectName("CardTitle")
        pick = QPushButton("هەڵبژاردنی وێنە")
        pick.setObjectName("GhostBtn")
        pick.clicked.connect(self.pick_image_studio)
        top.addWidget(self.img_file_lbl, 1)
        top.addWidget(pick)
        cl.addLayout(top)

        row1 = QHBoxLayout()
        self.img_fmt = QComboBox()
        self.img_fmt.addItems(["PNG", "JPG", "WEBP", "PDF", "BMP", "ICO", "TIFF"])
        self.img_scale = QComboBox()
        self.img_scale.addItems([
            "1.0x (Original)", "2.0x (Upscale HD)", "3.0x (Upscale Ultra)", "4.0x (Upscale Max)",
            "0.75x (Downscale)", "0.5x (Half Size)", "0.25x (Tiny)",
        ])
        self.img_rot = QComboBox()
        self.img_rot.addItems(["0°", "90°", "180°", "270°"])
        row1.addWidget(QLabel("Format:"))
        row1.addWidget(self.img_fmt)
        row1.addWidget(QLabel("Scale:"))
        row1.addWidget(self.img_scale, 1)
        row1.addWidget(self.img_rot)
        cl.addLayout(row1)

        q_row = QHBoxLayout()
        self.img_q_lbl = QLabel("Quality: 90%")
        self.img_q_slider = QSlider(Qt.Horizontal)
        self.img_q_slider.setRange(10, 100)
        self.img_q_slider.setValue(90)
        self.img_q_slider.valueChanged.connect(lambda v: self.img_q_lbl.setText(f"Quality: {v}%"))
        q_row.addWidget(self.img_q_lbl)
        q_row.addWidget(self.img_q_slider, 1)
        cl.addLayout(q_row)

        s_row = QHBoxLayout()
        self.img_sharp_lbl = QLabel("Sharpness: 1.0x")
        self.img_sharp = QSlider(Qt.Horizontal)
        self.img_sharp.setRange(5, 25)
        self.img_sharp.setValue(10)
        self.img_sharp.valueChanged.connect(lambda v: self.img_sharp_lbl.setText(f"Sharpness: {v/10:.1f}x"))

        self.img_cont_lbl = QLabel("Contrast: 1.0x")
        self.img_cont = QSlider(Qt.Horizontal)
        self.img_cont.setRange(5, 20)
        self.img_cont.setValue(10)
        self.img_cont.valueChanged.connect(lambda v: self.img_cont_lbl.setText(f"Contrast: {v/10:.1f}x"))

        self.img_bright_lbl = QLabel("Brightness: 1.0x")
        self.img_bright = QSlider(Qt.Horizontal)
        self.img_bright.setRange(5, 20)
        self.img_bright.setValue(10)
        self.img_bright.valueChanged.connect(lambda v: self.img_bright_lbl.setText(f"Brightness: {v/10:.1f}x"))

        self.img_gray = QCheckBox("Grayscale")
        s_row.addWidget(self.img_sharp_lbl)
        s_row.addWidget(self.img_sharp, 1)
        s_row.addWidget(self.img_cont_lbl)
        s_row.addWidget(self.img_cont, 1)
        s_row.addWidget(self.img_bright_lbl)
        s_row.addWidget(self.img_bright, 1)
        s_row.addWidget(self.img_gray)
        cl.addLayout(s_row)

        self.img_run_btn = QPushButton("✨ جێبەجێکردن و خەزنکردنی وێنە")
        self.img_run_btn.setObjectName("PrimaryBtn")
        self.img_run_btn.clicked.connect(self.run_image_studio)
        cl.addWidget(self.img_run_btn)
        layout.addWidget(card)

        # Extra Pro Image Actions
        pro_lbl = QLabel("Pro Image Tools")
        pro_lbl.setObjectName("SectionTitle")
        layout.addWidget(pro_lbl)

        grid = QGridLayout()
        grid.setSpacing(10)
        img_pro_tools = [
            ("🪄  Remove Background", "لابردنی باکگراوندی وێنە (Transparent PNG)", self.act_img_nobg),
            ("💧  Add Text Watermark", "نووسینی ناو یان لۆگۆ لە گۆشەی وێنە", self.act_img_wm),
            ("🛡  Strip EXIF Metadata", "سڕینەوەی شوێنی GPS و زانیاری کامێرا بۆ پاراستنی نهێنی", self.act_img_exif),
            ("🎨  Extract Color Palette", "دەرهێنانی ٦ ڕەنگی سەرەکی وێنەکە بە کۆدی HEX", self.act_img_palette),
        ]
        for idx, (name, desc, fn) in enumerate(img_pro_tools):
            c = QFrame()
            c.setObjectName("Card")
            vl = QVBoxLayout(c)
            vl.setContentsMargins(14, 12, 14, 12)
            l1 = QLabel(name)
            l1.setObjectName("CardTitle")
            l2 = QLabel(desc)
            l2.setObjectName("MutedText")
            l2.setWordWrap(True)
            b = QPushButton("Run")
            b.setObjectName("GhostBtn")
            b.clicked.connect(fn)
            vl.addWidget(l1)
            vl.addWidget(l2, 1)
            vl.addWidget(b)
            grid.addWidget(c, idx // 2, idx % 2)
        layout.addLayout(grid)

        self.img_status = QLabel("ئامادەیە")
        self.img_status.setObjectName("MutedText")
        layout.addWidget(self.img_status)
        layout.addStretch()
        return page

    # ---------- PAGE 3: VIDEO & AUDIO PRO STUDIO ----------
    def _page_video_studio(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(26, 20, 26, 20)
        layout.setSpacing(12)

        t = QLabel("Video & Audio Pro Studio")
        t.setObjectName("PageTitle")
        layout.addWidget(t)

        card = QFrame()
        card.setObjectName("Card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(18, 16, 18, 16)
        cl.setSpacing(10)

        top = QHBoxLayout()
        self.vid_file_lbl = QLabel("هیچ ڤیدیۆ یان دەنگێک هەڵنەبژێردراوە")
        self.vid_file_lbl.setObjectName("CardTitle")
        pick = QPushButton("هەڵبژاردنی ڤیدیۆ/دەنگ")
        pick.setObjectName("GhostBtn")
        pick.clicked.connect(self.pick_video_studio)
        top.addWidget(self.vid_file_lbl, 1)
        top.addWidget(pick)
        cl.addLayout(top)

        row1 = QHBoxLayout()
        self.vid_fmt = QComboBox()
        self.vid_fmt.addItems(["MP4", "MKV", "MOV", "WEBM", "AVI", "GIF", "MP3", "WAV", "M4A", "FLAC"])
        self.vid_res = QComboBox()
        self.vid_res.addItems(["Original", "4K (2160p)", "1080p (Full HD)", "720p (HD)", "480p (SD)"])
        self.vid_fps = QComboBox()
        self.vid_fps.addItems(["Original", "60", "30", "24"])
        row1.addWidget(QLabel("Format:"))
        row1.addWidget(self.vid_fmt)
        row1.addWidget(QLabel("Resolution:"))
        row1.addWidget(self.vid_res, 1)
        row1.addWidget(QLabel("FPS:"))
        row1.addWidget(self.vid_fps)
        cl.addLayout(row1)

        row2 = QHBoxLayout()
        self.vid_crf = QComboBox()
        self.vid_crf.addItems([
            "16 — Ultra High Quality", "18 — High Quality", "23 — Balanced",
            "28 — Compressed (Small)", "32 — Tiny (WhatsApp)",
        ])
        self.vid_crf.setCurrentIndex(2)
        self.vid_ab = QComboBox()
        self.vid_ab.addItems(["320k", "192k", "128k", "64k"])
        self.vid_ab.setCurrentIndex(1)
        row2.addWidget(QLabel("Quality:"))
        row2.addWidget(self.vid_crf, 1)
        row2.addWidget(QLabel("Audio:"))
        row2.addWidget(self.vid_ab)
        cl.addLayout(row2)

        row3 = QHBoxLayout()
        self.vid_start = QLineEdit()
        self.vid_start.setPlaceholderText("Trim Start (00:00:05)")
        self.vid_end = QLineEdit()
        self.vid_end.setPlaceholderText("Trim End (00:01:30)")
        self.vid_sharp = QCheckBox("Sharpen Upscale")
        self.vid_mute = QCheckBox("Mute Audio")
        row3.addWidget(self.vid_start)
        row3.addWidget(self.vid_end)
        row3.addWidget(self.vid_sharp)
        row3.addWidget(self.vid_mute)
        cl.addLayout(row3)

        self.vid_run_btn = QPushButton("🎬 جێبەجێکردن و کۆنڤێرت")
        self.vid_run_btn.setObjectName("PrimaryBtn")
        self.vid_run_btn.clicked.connect(self.run_video_studio)
        cl.addWidget(self.vid_run_btn)
        layout.addWidget(card)

        pro_lbl = QLabel("Pro Video & Audio Actions")
        pro_lbl.setObjectName("SectionTitle")
        layout.addWidget(pro_lbl)

        grid = QGridLayout()
        grid.setSpacing(10)
        vid_pro = [
            ("🎞  Merge Videos", "لێکدانی چەند ڤیدیۆیەک و کردنی بە یەک ڤیدیۆ", self.act_vid_merge),
            ("⏩  Speed (Slow-Mo / Fast)", "گۆڕینی خێرایی ڤیدیۆ (0.5x تا 2.0x)", self.act_vid_speed),
            ("📸  Extract Thumbnail", "دەرهێنانی وێنەیەکی ڕوون لە چرکەیەکی دیاریکراوی ڤیدیۆ", self.act_vid_thumb),
            ("🔊  Audio Boost / Normalize", "بەرزکردنەوەی دەنگ (+6/+12 dB) یان هاوسەنگکردن", self.act_audio_boost),
        ]
        for idx, (name, desc, fn) in enumerate(vid_pro):
            c = QFrame()
            c.setObjectName("Card")
            vl = QVBoxLayout(c)
            vl.setContentsMargins(14, 12, 14, 12)
            l1 = QLabel(name)
            l1.setObjectName("CardTitle")
            l2 = QLabel(desc)
            l2.setObjectName("MutedText")
            l2.setWordWrap(True)
            b = QPushButton("Run")
            b.setObjectName("GhostBtn")
            b.clicked.connect(fn)
            vl.addWidget(l1)
            vl.addWidget(l2, 1)
            vl.addWidget(b)
            grid.addWidget(c, idx // 2, idx % 2)
        layout.addLayout(grid)

        self.vid_status = QLabel("ئامادەیە")
        self.vid_status.setObjectName("MutedText")
        layout.addWidget(self.vid_status)
        layout.addStretch()
        return page

    # ---------- PAGE 4: PRO IT & DEV TOOLKIT ----------
    def _page_pro_toolkit(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(26, 20, 26, 20)
        layout.setSpacing(12)

        t = QLabel("Pro IT, Security & Dev Toolkit")
        t.setObjectName("PageTitle")
        layout.addWidget(t)

        sub = QLabel("ئامرازە پڕۆفیشناڵەکان بۆ ئایتی، ئاسایش، دیزاینەر و گەشەپێدەران:")
        sub.setObjectName("MutedText")
        layout.addWidget(sub)

        grid = QGridLayout()
        grid.setSpacing(10)
        pro_tools_list = [
            ("🔐  AES-256 Encrypt File", "قوفڵکردنی هەر فایلێک بە ئینکریپشنی سەربازی (.beeenc)", self.act_vault_encrypt),
            ("🔓  AES-256 Decrypt File", "کردنەوەی فایلی قوفڵکراوی .beeenc بە پاسۆرد", self.act_vault_decrypt),
            ("🔍  Hash Verifier (SHA-256)", "دەرهێنانی MD5 / SHA-1 / SHA-256 / SHA-512ـی هەر فایلێک", self.act_file_hash),
            ("📦  Create ZIP Archive", "پەستانەوە و کردنی چەند فایلێک بە ZIP", self.act_zip_create),
            ("📂  Safe Archive Extract", "دەرهێنانی ZIP / TAR.GZ بە پاراستن لە Zip-Slip", self.act_zip_extract),
            ("📱  QR Code Generator", "دروستکردنی QR Codeـی ڕوون بۆ لینک، وایفای یان دەق", self.act_qr_gen),
            ("🔎  Duplicate File Finder", "دۆزینەوەی فایلە دووبارەکان لە ناو هەر فۆڵدەرێکدا (SHA-256)", self.act_find_dupes),
            ("🔁  Bulk File Renamer", "گۆڕینی ناوی دەیان فایل پێکەوە (Prefix / Replace)", self.act_bulk_rename),
            ("🔄  JSON ↔ YAML Converter", "گۆڕینی فایلی کۆنفگ لە نێوان JSON و YAML دا", self.act_json_yaml),
        ]
        for idx, (name, desc, fn) in enumerate(pro_tools_list):
            c = QFrame()
            c.setObjectName("Card")
            vl = QVBoxLayout(c)
            vl.setContentsMargins(14, 12, 14, 12)
            vl.setSpacing(5)
            l1 = QLabel(name)
            l1.setObjectName("CardTitle")
            l2 = QLabel(desc)
            l2.setObjectName("MutedText")
            l2.setWordWrap(True)
            b = QPushButton("Open Tool")
            b.setObjectName("PrimaryBtn")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(fn)
            vl.addWidget(l1)
            vl.addWidget(l2, 1)
            vl.addWidget(b)
            grid.addWidget(c, idx // 3, idx % 3)

        layout.addLayout(grid)
        self.pro_status = QLabel("ئامادەیە")
        self.pro_status.setObjectName("MutedText")
        layout.addWidget(self.pro_status)
        layout.addStretch()
        return page

    # ---------- PAGES 5-8: PRESETS, WATCH, THEME, ENGINES ----------
    def _page_presets(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(26, 20, 26, 20)
        layout.setSpacing(12)
        t = QLabel("Quick Presets")
        t.setObjectName("PageTitle")
        layout.addWidget(t)
        presets = [
            ("🎬  Video → Small MP4 (WhatsApp)", "MP4", "Small Size", "ڤیدیۆ قەبارە گەورەکان بچووک دەکاتەوە."),
            ("🎵  Video → Extract Audio (MP3)", "MP3", "High Quality", "دەنگی ناو هەر ڤیدیۆیەک دەردەهێنێت."),
            ("🖼  Images → Web-Ready WEBP", "WEBP", "Balanced", "وێنەکان دەکاتە WEBP بە قەبارەیەکی زۆر کەم."),
            ("📄  Word / PowerPoint / Images → PDF", "PDF", "High Quality", "دۆکیۆمێنت و وێنەکان دەکاتە PDF."),
        ]
        for name, fmt, qual, desc in presets:
            card = QFrame()
            card.setObjectName("Card")
            cl = QHBoxLayout(card)
            cl.setContentsMargins(16, 12, 16, 12)
            txt = QVBoxLayout()
            l1 = QLabel(name)
            l1.setObjectName("CardTitle")
            l2 = QLabel(desc)
            l2.setObjectName("MutedText")
            txt.addWidget(l1)
            txt.addWidget(l2)
            btn = QPushButton("Use Preset")
            btn.setObjectName("PrimaryBtn")
            btn.clicked.connect(lambda _, f=fmt, q=qual: self.run_preset(f, q))
            cl.addLayout(txt, 1)
            cl.addWidget(btn)
            layout.addWidget(card)
        layout.addStretch()
        return page

    def _page_watch(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(26, 20, 26, 20)
        layout.setSpacing(14)
        t = QLabel("Watch Folders")
        t.setObjectName("PageTitle")
        layout.addWidget(t)
        card = QFrame()
        card.setObjectName("Card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(18, 18, 18, 18)
        cl.setSpacing(12)
        desc = QLabel("فۆڵدەرێک دیاری بکە؛ هەر فایلێکی نوێی تێدا دابنێیت بەرنامەکە خۆکارانە کۆنڤێرتی دەکات!")
        desc.setObjectName("MutedText")
        cl.addWidget(desc)
        self.watch_lbl = QLabel("هیچ فۆڵدەرێک دیاری نەکراوە")
        self.watch_lbl.setObjectName("CardTitle")
        cl.addWidget(self.watch_lbl)
        row = QHBoxLayout()
        pick = QPushButton("Choose Folder")
        pick.setObjectName("GhostBtn")
        pick.clicked.connect(self.pick_watch_folder)
        self.watch_fmt = QComboBox()
        self.watch_fmt.addItems(["PDF", "PNG", "JPG", "WEBP", "MP4", "MP3"])
        self.watch_toggle = QPushButton("Start Watching")
        self.watch_toggle.setObjectName("PrimaryBtn")
        self.watch_toggle.clicked.connect(self.toggle_watch_folder)
        row.addWidget(pick)
        row.addWidget(self.watch_fmt)
        row.addWidget(self.watch_toggle)
        row.addStretch()
        cl.addLayout(row)
        layout.addWidget(card)
        layout.addStretch()
        return page

    def _page_theme(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(26, 20, 26, 20)
        layout.setSpacing(12)
        t = QLabel("Theme")
        t.setObjectName("PageTitle")
        layout.addWidget(t)
        for name, colors in THEMES.items():
            card = QFrame()
            card.setObjectName("Card")
            cl = QHBoxLayout(card)
            cl.setContentsMargins(16, 14, 16, 14)
            swatch = QLabel()
            swatch.setFixedSize(26, 26)
            swatch.setStyleSheet(f"background:{colors['accent']}; border-radius:13px;")
            lbl = QLabel(name)
            lbl.setObjectName("CardTitle")
            btn = QPushButton("Apply")
            btn.setObjectName("PrimaryBtn")
            btn.clicked.connect(lambda _, n=name: self.apply_theme(n))
            cl.addWidget(swatch)
            cl.addSpacing(10)
            cl.addWidget(lbl, 1)
            cl.addWidget(btn)
            layout.addWidget(card)
        layout.addStretch()
        return page

    def _page_engines_security(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(26, 20, 26, 20)
        layout.setSpacing(10)
        t = QLabel("Engines & Security")
        t.setObjectName("PageTitle")
        layout.addWidget(t)
        engines = [
            ("Pillow (Image Studio: Convert, Upscale 2x–4x, EXIF, Palette, Watermark)", eng.HAS_PILLOW),
            ("FFmpeg (Video & Audio Pro: 4K/1080p, Merge, Speed, Trim, Boost, GIF)", eng.HAS_FFMPEG),
            ("pypdf + pypdfium2 + fpdf2 (PDF Pro: 12 Tools)", eng.HAS_PYPDF and eng.HAS_PDFIUM and eng.HAS_FPDF),
            ("pdf2docx + python-docx (PDF ↔ DOCX ↔ TXT)", eng.HAS_PDF2DOCX and eng.HAS_DOCX),
            ("cryptography + qrcode + PyYAML + openpyxl (Pro IT & Dev Toolkit)", pro.HAS_QR and pro.HAS_YAML and eng.HAS_OPENPYXL),
            ("AI rembg (Optional Deep-Learning BG Remover — fallback built-in)", pro.HAS_REMBG),
        ]
        for name, ok in engines:
            card = QFrame()
            card.setObjectName("Card")
            cl = QHBoxLayout(card)
            cl.setContentsMargins(16, 10, 16, 10)
            l1 = QLabel(name)
            l1.setObjectName("CardTitle")
            badge = QLabel("✓ Active" if ok else "○ Optional")
            badge.setStyleSheet("color:#34d399; font-weight:bold;" if ok else "color:#fbbf24; font-weight:bold;")
            cl.addWidget(l1, 1)
            cl.addWidget(badge)
            layout.addWidget(card)

        rc_card = QFrame()
        rc_card.setObjectName("Card")
        rcl = QHBoxLayout(rc_card)
        rcl.setContentsMargins(16, 12, 16, 12)
        rc_info = QVBoxLayout()
        rc_t = QLabel("🖱  Windows Right-Click Menu (Convert with Bee Convert)")
        rc_t.setObjectName("CardTitle")
        rc_d = QLabel("کلیک-ڕاست لەسەر هەر فایلێکی ویندۆز بکە و ڕاستەوخۆ بیگۆڕە بە Bee Convert (پێویستی بە Admin نییە).")
        rc_d.setObjectName("MutedText")
        rc_info.addWidget(rc_t)
        rc_info.addWidget(rc_d)
        self.rc_btn = QPushButton("Remove Right-Click Menu" if pro.is_context_menu_installed() else "Enable Right-Click Menu")
        self.rc_btn.setObjectName("PrimaryBtn")
        self.rc_btn.setCursor(Qt.PointingHandCursor)
        self.rc_btn.clicked.connect(self.toggle_context_menu)
        rcl.addLayout(rc_info, 1)
        self.test_donut_btn = QPushButton("🍩 Test Donut")
        self.test_donut_btn.setObjectName("GhostBtn")
        self.test_donut_btn.setCursor(Qt.PointingHandCursor)
        self.test_donut_btn.clicked.connect(self.test_donut_wheel)
        rcl.addWidget(self.test_donut_btn)
        rcl.addWidget(self.rc_btn)
        layout.addWidget(rc_card)
        layout.addStretch()
        return page

    # ---------- CORE HANDLERS ----------

    def open_command_palette(self):
        commands = [
            ("🏠  Home — Universal Converter", "home convert drag drop all", lambda: self.switch_page(0)),
            ("📎  PDF: Merge PDFs", "pdf merge combine join", self.act_pdf_merge),
            ("✂  PDF: Split / Extract Pages", "pdf split extract pages", self.act_pdf_split),
            ("🗑  PDF: Delete Pages", "pdf delete remove pages", self.act_pdf_delete),
            ("🗜  PDF: Compress PDF", "pdf compress shrink size", self.act_pdf_compress),
            ("💧  PDF: Watermark PDF", "pdf watermark stamp confidential", self.act_pdf_watermark),
            ("🔢  PDF: Add Page Numbers", "pdf page numbers footer", self.act_pdf_numbers),
            ("🔄  PDF: Rotate PDF", "pdf rotate 90 180", self.act_pdf_rotate),
            ("🔒  PDF: Protect PDF (Password)", "pdf protect lock password encrypt", self.act_pdf_protect),
            ("🔓  PDF: Unlock PDF", "pdf unlock decrypt password", self.act_pdf_unlock),
            ("🖼  PDF: Extract Embedded Images", "pdf extract images photos", self.act_pdf_extract_imgs),
            ("📚  PDF: Images → Single PDF", "images photos to pdf", self.act_imgs_to_pdf),
            ("📝  PDF: PDF → Word (DOCX)", "pdf to word docx", self.act_pdf_to_docx),
            ("🖼  Image: Quality, Upscale 2x–4x & Editor", "image upscale resize quality compress sharpen contrast", lambda: self.switch_page(2)),
            ("🪄  Image: Remove Background", "image remove background transparent png", self.act_img_nobg),
            ("💧  Image: Add Text Watermark", "image watermark text logo", self.act_img_wm),
            ("🛡  Image: Strip EXIF Metadata (Privacy)", "image exif strip gps metadata privacy", self.act_img_exif),
            ("🎨  Image: Extract Color Palette (HEX)", "image color palette hex design", self.act_img_palette),
            ("🎬  Video: 4K/1080p Upscale, CRF Quality & Trim", "video 4k 1080p compress crf trim mute fps", lambda: self.switch_page(3)),
            ("🎞  Video: Merge Multiple Videos", "video merge concat join clips", self.act_vid_merge),
            ("⏩  Video: Change Speed (Slow-Mo / Fast)", "video speed slow fast timelapse", self.act_vid_speed),
            ("📸  Video: Extract Thumbnail Frame", "video thumbnail frame screenshot png", self.act_vid_thumb),
            ("🔊  Audio: Boost / Loudness Normalize", "audio boost volume normalize loudnorm", self.act_audio_boost),
            ("🔐  Security: AES-256 Encrypt File Vault", "encrypt aes 256 lock vault password", self.act_vault_encrypt),
            ("🔓  Security: AES-256 Decrypt File Vault", "decrypt aes 256 unlock vault", self.act_vault_decrypt),
            ("🔍  IT: File Hash Verifier (MD5/SHA-256)", "hash sha256 md5 sha512 verify checksum", self.act_file_hash),
            ("📦  Archive: Create ZIP", "zip archive compress files", self.act_zip_create),
            ("📂  Archive: Safe Extract (ZIP / TAR.GZ)", "unzip extract archive tar gz", self.act_zip_extract),
            ("📱  Utility: QR Code Generator", "qr code generator url wifi", self.act_qr_gen),
            ("🔎  IT: Duplicate File Finder", "duplicate finder folder sha256", self.act_find_dupes),
            ("🔁  Utility: Bulk File Renamer", "bulk rename files prefix replace", self.act_bulk_rename),
            ("🔄  Dev: JSON ↔ YAML Converter", "json yaml config dev", self.act_json_yaml),
            ("📁  Watch Folders (Auto-Convert)", "watch folder auto convert", lambda: self.switch_page(6)),
            ("🎨  Switch Dark Theme", "theme dark purple gold blue emerald", lambda: self.switch_page(7)),
            ("🖱  Windows Right-Click Menu Settings", "right click context menu windows explorer", lambda: self.switch_page(8)),
        ]
        dlg = CommandPaletteDialog(commands, self)
        if dlg.exec() == QDialog.Accepted and callable(dlg.selected_action):
            dlg.selected_action()

    def test_donut_wheel(self):
        f, _ = QFileDialog.getOpenFileName(self, "فایلێک هەڵبژێرە بۆ تاقیکردنەوەی مینیوە بازنەییەکە")
        if f:
            self._donut = DonutWheelOverlay(f)
            self._donut.open_full_app.connect(lambda p: (self.switch_page(0), self.on_files_added([p]), self.activateWindow()))
            self._donut.show()

    def toggle_context_menu(self):
        try:
            if pro.is_context_menu_installed():
                msg = pro.uninstall_context_menu()
                self.rc_btn.setText("Enable Right-Click Menu")
            else:
                msg = pro.install_context_menu()
                self.rc_btn.setText("Remove Right-Click Menu")
            QMessageBox.information(self, "Windows Right-Click Menu", msg)
        except Exception as e:
            QMessageBox.critical(self, "هەڵە", str(e))

    def switch_page(self, idx: int):
        self.stack.setCurrentIndex(idx)
        for i, b in enumerate(self.nav_buttons):
            b.setChecked(i == idx)

    def on_files_added(self, files):
        self.pending_files = files
        cat = eng.detect_category(files[0])
        targets = eng.TARGETS_BY_CATEGORY.get(cat, [])
        if not targets:
            QMessageBox.warning(self, "Unsupported", f"جۆری ئەم فایلە ناسراو نییە:\n{os.path.basename(files[0])}")
            return
        self.selected_lbl.setText(
            f"Selected: {os.path.basename(files[0])}" if len(files) == 1
            else f"Selected: {len(files)} files ({os.path.basename(files[0])} + ...)"
        )
        while self.fmt_row.count():
            it = self.fmt_row.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self.format_buttons = []
        for fmt in targets:
            btn = QPushButton(fmt)
            btn.setObjectName("FormatPill")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda checked, f=fmt: self.select_format(f))
            self.fmt_row.addWidget(btn)
            self.format_buttons.append(btn)
        self.fmt_row.addStretch()
        self.select_format(targets[0])
        self.progress_bar.setValue(0)
        self.progress_lbl.setText("فۆرمات هەڵبژێرە و کلیک لە Convert Now بکە")
        self.action_card.show()

    def select_format(self, fmt: str):
        self.selected_format = fmt
        for b in self.format_buttons:
            b.setChecked(b.text() == fmt)

    def start_batch_conversion(self):
        if not self.pending_files or not self.selected_format:
            return
        self.convert_btn.setEnabled(False)
        self.worker = BatchConvertWorker(self.pending_files, self.selected_format, self.quality_combo.currentText())
        self.worker.progress.connect(lambda v, s: (self.progress_bar.setValue(v), self.progress_lbl.setText(s)))
        self.worker.file_done.connect(self.add_history_record)
        self.worker.finished_all.connect(self.on_batch_done)
        self.worker.start()

    def on_batch_done(self, ok: int, fail: int):
        self.convert_btn.setEnabled(True)
        self.progress_lbl.setText(f"✓ تەواو بوو! {ok} فایل گۆڕدرا." if fail == 0 else f"تەواو بوو: {ok} سەرکەوتوو، {fail} هەڵە.")

    def run_studio_task(self, status_lbl: QLabel, btn: QPushButton, fmt_badge: str, fn, *args, **kwargs):
        if btn:
            btn.setEnabled(False)
        status_lbl.setText("⏳ خەریکە کار دەکات، تکایە چاوەڕێ بە...")
        self.studio_worker = StudioTaskWorker(fn, fmt_badge, *args, **kwargs)
        self.studio_worker.done.connect(lambda fb, out: self._on_studio_done(status_lbl, btn, fb, out))
        self.studio_worker.failed.connect(lambda err: self._on_studio_err(status_lbl, btn, err))
        self.studio_worker.start()

    def _on_studio_done(self, status_lbl, btn, fmt_badge, out_path):
        if btn:
            btn.setEnabled(True)
        status_lbl.setText(f"✓ تەواو بوو: {os.path.basename(out_path)}")
        if os.path.exists(out_path):
            self.add_history_record({
                "format": fmt_badge.upper(),
                "name": os.path.basename(out_path),
                "output_path": out_path,
                "date": datetime.date.today().isoformat(),
            })
        QMessageBox.information(self, "Bee Convert", f"بە سەرکەوتوویی تەواو بوو!\n{out_path}")

    def _on_studio_err(self, status_lbl, btn, err):
        if btn:
            btn.setEnabled(True)
        status_lbl.setText(f"هەڵە: {err}")
        QMessageBox.critical(self, "هەڵە", err)

    # ---------- PDF PRO HANDLERS ----------
    def act_pdf_merge(self):
        files, _ = QFileDialog.getOpenFileNames(self, "دوو یان زیاتر PDF هەڵبژێرە", "", "PDF Files (*.pdf)")
        if len(files) >= 2:
            self.run_studio_task(self.pdf_status, None, "PDF", eng.pdf_merge, files)

    def act_pdf_split(self):
        f, _ = QFileDialog.getOpenFileName(self, "PDF هەڵبژێرە", "", "PDF Files (*.pdf)")
        if f:
            rng, ok = QInputDialog.getText(self, "Split PDF", "ژمارەی پەڕەکان بنووسە (وەک: 1-3, 5):")
            if ok and rng.strip():
                self.run_studio_task(self.pdf_status, None, "PDF", eng.pdf_split, f, rng)

    def act_pdf_delete(self):
        f, _ = QFileDialog.getOpenFileName(self, "PDF هەڵبژێرە", "", "PDF Files (*.pdf)")
        if f:
            rng, ok = QInputDialog.getText(self, "Delete Pages", "کام پەڕانە بسڕدرێنەوە؟ (وەک: 2, 4-5):")
            if ok and rng.strip():
                self.run_studio_task(self.pdf_status, None, "PDF", pro.pdf_delete_pages, f, rng)

    def act_pdf_compress(self):
        f, _ = QFileDialog.getOpenFileName(self, "PDF هەڵبژێرە", "", "PDF Files (*.pdf)")
        if f:
            self.run_studio_task(self.pdf_status, None, "PDF", eng.pdf_compress, f)

    def act_pdf_watermark(self):
        f, _ = QFileDialog.getOpenFileName(self, "PDF هەڵبژێرە", "", "PDF Files (*.pdf)")
        if f:
            txt, ok = QInputDialog.getText(self, "Watermark PDF", "دەقی مۆرەکە بنووسە (وەک CONFIDENTIAL):")
            if ok and txt.strip():
                self.run_studio_task(self.pdf_status, None, "PDF", pro.pdf_watermark, f, txt.strip())

    def act_pdf_numbers(self):
        f, _ = QFileDialog.getOpenFileName(self, "PDF هەڵبژێرە", "", "PDF Files (*.pdf)")
        if f:
            self.run_studio_task(self.pdf_status, None, "PDF", pro.pdf_add_page_numbers, f)

    def act_pdf_rotate(self):
        f, _ = QFileDialog.getOpenFileName(self, "PDF هەڵبژێرە", "", "PDF Files (*.pdf)")
        if f:
            ang, ok = QInputDialog.getItem(self, "Rotate PDF", "گۆشە:", ["90", "180", "270"], 0, False)
            if ok:
                self.run_studio_task(self.pdf_status, None, "PDF", eng.pdf_rotate, f, int(ang))

    def act_pdf_protect(self):
        f, _ = QFileDialog.getOpenFileName(self, "PDF هەڵبژێرە", "", "PDF Files (*.pdf)")
        if f:
            pw, ok = QInputDialog.getText(self, "Protect PDF", "پاسۆردی نوێ:", QLineEdit.Password)
            if ok and pw:
                self.run_studio_task(self.pdf_status, None, "PDF", eng.pdf_protect, f, pw)

    def act_pdf_unlock(self):
        f, _ = QFileDialog.getOpenFileName(self, "PDF هەڵبژێرە", "", "PDF Files (*.pdf)")
        if f:
            pw, ok = QInputDialog.getText(self, "Unlock PDF", "پاسۆردی ئێستا:", QLineEdit.Password)
            if ok:
                self.run_studio_task(self.pdf_status, None, "PDF", eng.pdf_unlock, f, pw)

    def act_pdf_extract_imgs(self):
        f, _ = QFileDialog.getOpenFileName(self, "PDF هەڵبژێرە", "", "PDF Files (*.pdf)")
        if f:
            self.run_studio_task(self.pdf_status, None, "PNG", pro.pdf_extract_images, f)

    def act_imgs_to_pdf(self):
        files, _ = QFileDialog.getOpenFileNames(self, "وێنەکان هەڵبژێرە", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if files:
            self.run_studio_task(self.pdf_status, None, "PDF", eng.images_to_single_pdf, files)

    def act_pdf_to_docx(self):
        f, _ = QFileDialog.getOpenFileName(self, "PDF هەڵبژێرە", "", "PDF Files (*.pdf)")
        if f:
            self.run_studio_task(self.pdf_status, None, "DOCX", eng.convert_single_file, f, "DOCX")

    # ---------- IMAGE PRO HANDLERS ----------
    def pick_image_studio(self):
        f, _ = QFileDialog.getOpenFileName(self, "وێنە هەڵبژێرە", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp *.tiff *.gif)")
        if f:
            self.img_studio_file = f
            self.img_file_lbl.setText(f"{os.path.basename(f)}  ({os.path.getsize(f)/1024:.1f} KB)")

    def run_image_studio(self):
        if not self.img_studio_file:
            QMessageBox.warning(self, "ئاگاداری", "سەرەتا وێنەیەک هەڵبژێرە!")
            return
        scale = float(self.img_scale.currentText().split("x")[0])
        rot = int(self.img_rot.currentText().replace("°", ""))
        fmt = self.img_fmt.currentText()
        self.run_studio_task(
            self.img_status, self.img_run_btn, fmt, eng.process_image_studio,
            self.img_studio_file, target_fmt=fmt, quality=self.img_q_slider.value(),
            scale_factor=scale, sharpness=self.img_sharp.value()/10.0,
            contrast=self.img_cont.value()/10.0, brightness=self.img_bright.value()/10.0,
            grayscale=self.img_gray.isChecked(), rotate_deg=rot,
        )

    def act_img_nobg(self):
        f, _ = QFileDialog.getOpenFileName(self, "وێنە هەڵبژێرە", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if f:
            self.run_studio_task(self.img_status, None, "PNG", pro.image_remove_background, f)

    def act_img_wm(self):
        f, _ = QFileDialog.getOpenFileName(self, "وێنە هەڵبژێرە", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if f:
            txt, ok = QInputDialog.getText(self, "Image Watermark", "دەقی مۆرەکە بنووسە:")
            if ok and txt.strip():
                self.run_studio_task(self.img_status, None, "PNG", pro.image_add_watermark, f, txt.strip())

    def act_img_exif(self):
        f, _ = QFileDialog.getOpenFileName(self, "وێنە هەڵبژێرە", "", "Images (*.jpg *.jpeg *.png *.webp *.tiff)")
        if f:
            self.run_studio_task(self.img_status, None, "JPG", pro.image_strip_exif, f)

    def act_img_palette(self):
        f, _ = QFileDialog.getOpenFileName(self, "وێنە هەڵبژێرە", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if f:
            try:
                colors = pro.image_extract_palette(f, 6)
                QMessageBox.information(self, "Color Palette (HEX)", "٦ ڕەنگی سەرەکی وێنەکە:\n\n" + "\n".join(colors))
            except Exception as e:
                QMessageBox.critical(self, "هەڵە", str(e))

    # ---------- VIDEO PRO HANDLERS ----------
    def pick_video_studio(self):
        f, _ = QFileDialog.getOpenFileName(self, "ڤیدیۆ/دەنگ هەڵبژێرە", "", "Media (*.mp4 *.mkv *.mov *.avi *.webm *.mp3 *.wav *.m4a *.flac)")
        if f:
            self.vid_studio_file = f
            self.vid_file_lbl.setText(f"{os.path.basename(f)}  ({os.path.getsize(f)/(1024*1024):.1f} MB)")

    def run_video_studio(self):
        if not self.vid_studio_file:
            QMessageBox.warning(self, "ئاگاداری", "سەرەتا ڤیدیۆ یان دەنگێک هەڵبژێرە!")
            return
        crf = int(self.vid_crf.currentText().split()[0])
        fmt = self.vid_fmt.currentText()
        self.run_studio_task(
            self.vid_status, self.vid_run_btn, fmt, eng.process_video_studio,
            self.vid_studio_file, target_fmt=fmt, resolution=self.vid_res.currentText(),
            crf=crf, fps=self.vid_fps.currentText(), audio_bitrate=self.vid_ab.currentText(),
            mute_audio=self.vid_mute.isChecked(), sharpen_upscale=self.vid_sharp.isChecked(),
            start_time=self.vid_start.text(), end_time=self.vid_end.text(),
        )

    def act_vid_merge(self):
        files, _ = QFileDialog.getOpenFileNames(self, "دوو یان زیاتر ڤیدیۆ هەڵبژێرە", "", "Videos (*.mp4 *.mkv *.mov *.avi *.webm)")
        if len(files) >= 2:
            self.run_studio_task(self.vid_status, None, "MP4", pro.video_merge, files)

    def act_vid_speed(self):
        f, _ = QFileDialog.getOpenFileName(self, "ڤیدیۆ هەڵبژێرە", "", "Videos (*.mp4 *.mkv *.mov *.avi)")
        if f:
            sp, ok = QInputDialog.getItem(self, "Video Speed", "خێرایی هەڵبژێرە:", ["0.5", "0.75", "1.25", "1.5", "2.0"], 3, False)
            if ok:
                self.run_studio_task(self.vid_status, None, "MP4", pro.video_change_speed, f, float(sp))

    def act_vid_thumb(self):
        f, _ = QFileDialog.getOpenFileName(self, "ڤیدیۆ هەڵبژێرە", "", "Videos (*.mp4 *.mkv *.mov *.avi *.webm)")
        if f:
            ts, ok = QInputDialog.getText(self, "Extract Frame", "چرکە بنووسە (وەک 00:00:05):", text="00:00:02")
            if ok:
                self.run_studio_task(self.vid_status, None, "PNG", pro.video_extract_thumbnail, f, ts)

    def act_audio_boost(self):
        f, _ = QFileDialog.getOpenFileName(self, "ڤیدیۆ یان دەنگ هەڵبژێرە", "", "Media (*.mp4 *.mkv *.mp3 *.wav *.m4a)")
        if f:
            mode, ok = QInputDialog.getItem(self, "Audio Boost", "شێواز:", ["normalize", "boost6db", "boost12db", "reduce6db"], 0, False)
            if ok:
                self.run_studio_task(self.vid_status, None, "MP3", pro.audio_boost_or_normalize, f, mode)

    # ---------- PRO IT & DEV HANDLERS ----------
    def act_vault_encrypt(self):
        f, _ = QFileDialog.getOpenFileName(self, "فایل هەڵبژێرە بۆ قوفڵکردن (AES-256)")
        if f:
            pw, ok = QInputDialog.getText(self, "AES-256 Vault", "پاسۆردێکی بەهێز بنووسە:", QLineEdit.Password)
            if ok and pw:
                self.run_studio_task(self.pro_status, None, "VAULT", pro.encrypt_file_aes256, f, pw)

    def act_vault_decrypt(self):
        f, _ = QFileDialog.getOpenFileName(self, "فایلی .beeenc هەڵبژێرە", "", "Bee Vault (*.beeenc)")
        if f:
            pw, ok = QInputDialog.getText(self, "AES-256 Decrypt", "پاسۆردەکە بنووسە:", QLineEdit.Password)
            if ok and pw:
                self.run_studio_task(self.pro_status, None, "VAULT", pro.decrypt_file_aes256, f, pw)

    def act_file_hash(self):
        f, _ = QFileDialog.getOpenFileName(self, "فایل هەڵبژێرە بۆ پشکنینی Hash")
        if f:
            try:
                hashes = pro.compute_file_hashes(f)
                msg = "\n".join(f"{k}:\n{v}\n" for k, v in hashes.items())
                QMessageBox.information(self, f"Hashes — {os.path.basename(f)}", msg)
            except Exception as e:
                QMessageBox.critical(self, "هەڵە", str(e))

    def act_zip_create(self):
        files, _ = QFileDialog.getOpenFileNames(self, "فایلەکان هەڵبژێرە بۆ ZIP")
        if files:
            self.run_studio_task(self.pro_status, None, "ZIP", pro.create_zip_archive, files)

    def act_zip_extract(self):
        f, _ = QFileDialog.getOpenFileName(self, "ئەرشیڤ هەڵبژێرە", "", "Archives (*.zip *.tar *.gz *.tgz)")
        if f:
            self.run_studio_task(self.pro_status, None, "ZIP", pro.extract_archive_safe, f)

    def act_qr_gen(self):
        txt, ok = QInputDialog.getText(self, "QR Code Generator", "لینک یان دەق بنووسە:")
        if ok and txt.strip():
            self.run_studio_task(self.pro_status, None, "QR", pro.generate_qr_code, txt.strip())

    def act_find_dupes(self):
        folder = QFileDialog.getExistingDirectory(self, "فۆڵدەر هەڵبژێرە بۆ دۆزینەوەی فایلی دووبارە")
        if folder:
            try:
                dupes = pro.find_duplicate_files(folder)
                if not dupes:
                    QMessageBox.information(self, "Duplicate Finder", "هیچ فایلێکی دووبارە نەدۆزرایەوە!")
                else:
                    lines = [f"گرووپی دووبارە ({sz/1024:.1f} KB):\n  - " + "\n  - ".join(grp) for sz, grp in dupes[:10]]
                    QMessageBox.information(self, f"{len(dupes)} گرووپی دووبارە دۆزرایەوە", "\n\n".join(lines))
            except Exception as e:
                QMessageBox.critical(self, "هەڵە", str(e))

    def act_bulk_rename(self):
        files, _ = QFileDialog.getOpenFileNames(self, "فایلەکان هەڵبژێرە بۆ گۆڕینی ناو")
        if not files:
            return
        prefix, ok = QInputDialog.getText(self, "Bulk Rename", "پێشگر (Prefix) بنووسە (یان بە بەتاڵی جێی بهێڵە):")
        if not ok:
            return
        find_s, ok2 = QInputDialog.getText(self, "Bulk Rename", "وشەی گەڕان بۆ گۆڕین (ئارەزوومەندانە):")
        rep_s = ""
        if ok2 and find_s:
            rep_s, _ = QInputDialog.getText(self, "Bulk Rename", f"بیگۆڕە بە چی لەبری '{find_s}'؟")
        try:
            cnt = pro.bulk_rename_files(files, prefix=prefix, find_str=find_s, replace_str=rep_s)
            QMessageBox.information(self, "Bulk Rename", f"✓ ناوی {cnt} فایل بە سەرکەوتوویی گۆڕدرا!")
        except Exception as e:
            QMessageBox.critical(self, "هەڵە", str(e))

    def act_json_yaml(self):
        f, _ = QFileDialog.getOpenFileName(self, "JSON یان YAML هەڵبژێرە", "", "Config (*.json *.yaml *.yml)")
        if f:
            badge = "YAML" if f.lower().endswith(".json") else "JSON"
            self.run_studio_task(self.pro_status, None, badge, pro.convert_json_yaml, f)

    # ---------- PRESETS, WATCH, HISTORY, THEME ----------
    def run_preset(self, fmt: str, quality: str):
        files, _ = QFileDialog.getOpenFileNames(self, f"فایل هەڵبژێرە بۆ گۆڕین بۆ {fmt}")
        if not files:
            return
        self.switch_page(0)
        self.on_files_added(files)
        self.quality_combo.setCurrentText(quality)
        self.select_format(fmt)
        self.start_batch_conversion()

    def pick_watch_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "فۆڵدەر هەڵبژێرە")
        if folder:
            norm = os.path.normpath(folder).lower()
            if any(norm == b or norm.startswith(b + "\\") for b in eng.BLOCKED_WATCH_ROOTS):
                QMessageBox.warning(self, "Security", "ناتوانیت فۆڵدەری سیستەمی ویندۆز وەک Watch Folder دیاری بکەیت.")
                return
            self.watch_folder_path = folder
            self.watch_lbl.setText(folder)
            self.watch_seen = set(os.listdir(folder))

    def toggle_watch_folder(self):
        if not self.watch_folder_path:
            QMessageBox.information(self, "Watch Folder", "سەرەتا فۆڵدەرێک هەڵبژێرە!")
            return
        if self.watch_timer.isActive():
            self.watch_timer.stop()
            self.watch_toggle.setText("Start Watching")
        else:
            self.watch_seen = set(os.listdir(self.watch_folder_path))
            self.watch_timer.start(3000)
            self.watch_toggle.setText("Stop Watching (Active)")

    def check_watch_folder(self):
        if not self.watch_folder_path or not os.path.isdir(self.watch_folder_path):
            return
        current = set(os.listdir(self.watch_folder_path))
        new_files = current - self.watch_seen
        self.watch_seen = current
        out_dir = os.path.join(self.watch_folder_path, "Converted")
        target = self.watch_fmt.currentText()
        for fname in new_files:
            if fname.startswith(("~$", ".")) or fname.lower().endswith((".tmp", ".part", ".crdownload")):
                continue
            full = os.path.join(self.watch_folder_path, fname)
            if os.path.isfile(full) and not os.path.islink(full) and eng.detect_category(full) != "unknown":
                try:
                    out = eng.convert_single_file(full, target, "Balanced", out_dir)
                    self.add_history_record({
                        "format": target,
                        "name": os.path.basename(out),
                        "output_path": out,
                        "date": datetime.date.today().isoformat(),
                    })
                except Exception:
                    pass

    def load_history(self):
        if self.history_file.exists():
            try:
                data = json.loads(self.history_file.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    return [x for x in data if isinstance(x, dict) and {"format", "name", "output_path", "date"}.issubset(x.keys())][:50]
            except Exception:
                return []
        return []

    def save_history(self):
        try:
            self.history_file.write_text(json.dumps(self.history, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def add_history_record(self, rec: dict):
        self.history.insert(0, rec)
        self.history = self.history[:50]
        self.save_history()
        self.render_history()

    def clear_history(self):
        self.history = []
        self.save_history()
        self.render_history()

    def remove_history_item(self, idx: int):
        if 0 <= idx < len(self.history):
            self.history.pop(idx)
            self.save_history()
            self.render_history()

    def open_in_explorer(self, path: str):
        p = Path(path)
        if os.name == "nt" and p.exists():
            if p.is_file():
                subprocess.Popen(["explorer", "/select,", str(p.resolve())], shell=False)
            elif p.is_dir():
                subprocess.Popen(["explorer", str(p.resolve())], shell=False)

    def render_history(self):
        while self.history_layout.count() > 1:
            it = self.history_layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        query = self.search_input.text().strip().lower()
        shown = 0
        for idx, item in enumerate(self.history):
            if query and query not in item["name"].lower() and query not in item["format"].lower():
                continue
            card = QFrame()
            card.setObjectName("HistoryCard")
            rl = QHBoxLayout(card)
            rl.setContentsMargins(12, 9, 12, 9)
            rl.setSpacing(12)
            badge = QLabel(item["format"])
            badge.setFixedSize(48, 36)
            badge.setAlignment(Qt.AlignCenter)
            badge.setStyleSheet(
                f"background:{BADGE_COLORS.get(item['format'], '#4f46e5')}; color:white; font-weight:bold; font-size:10px; border-radius:8px;"
            )
            info = QVBoxLayout()
            info.setSpacing(1)
            l1 = QLabel(f"{item['format']}  ✓")
            l1.setObjectName("CardTitle")
            l2 = QLabel(f"{item['name']}  •  {item['date']}")
            l2.setObjectName("MutedText")
            info.addWidget(l1)
            info.addWidget(l2)
            ob = QPushButton("📂")
            ob.setObjectName("IconBtn")
            ob.clicked.connect(lambda _, p=item["output_path"]: self.open_in_explorer(p))
            db = QPushButton("✕")
            db.setObjectName("IconBtn")
            db.clicked.connect(lambda _, i=idx: self.remove_history_item(i))
            rl.addWidget(badge)
            rl.addLayout(info, 1)
            rl.addWidget(ob)
            rl.addWidget(db)
            self.history_layout.insertWidget(shown, card)
            shown += 1
        if shown == 0:
            empty = QLabel("هێشتا هیچ فایلێک کۆنڤێرت نەکراوە.")
            empty.setObjectName("MutedText")
            empty.setAlignment(Qt.AlignCenter)
            empty.setContentsMargins(0, 20, 0, 20)
            self.history_layout.insertWidget(0, empty)

    def apply_theme(self, theme_name: str):
        self.current_theme = theme_name
        t = THEMES[theme_name]
        btn_text = "#161513" if theme_name == "Bee Gold (Honey Dark)" else "#ffffff"
        self.setStyleSheet(f"""
            QMainWindow, #ContentArea {{ background-color: {t['bg']}; color: #f4f4f5; font-family: "Segoe UI", "Tahoma", sans-serif; }}
            #Sidebar {{ background-color: {t['sidebar']}; border-right: 1px solid {t['border']}; }}
            #BrandTitle {{ font-size: 16px; font-weight: 700; color: #ffffff; }}
            #BrandSub {{ font-size: 11px; color: #8b8b9e; }}
            #PageTitle {{ font-size: 21px; font-weight: 700; color: #ffffff; }}
            #SectionTitle {{ font-size: 15px; font-weight: 700; color: #ffffff; }}
            #CardTitle {{ font-size: 13px; font-weight: 600; color: #f4f4f5; }}
            #MutedText {{ font-size: 12px; color: #9ca3af; }}
            #NavBtn {{ text-align: left; padding: 9px 12px; border-radius: 8px; border: none; background: transparent; color: #b4b4c4; font-size: 13px; font-weight: 500; }}
            #NavBtn:hover {{ background-color: {t['card']}; color: #ffffff; }}
            #NavBtn:checked {{ background-color: {t['accent_soft']}; color: {t['accent_hover']}; font-weight: 600; }}
            #DropZone {{ background-color: {t['drop_bg']}; border: 1.5px solid {t['drop_border']}; border-radius: 14px; }}
            #DropZone[dragging="true"] {{ border: 2px dashed {t['accent']}; background-color: {t['accent_soft']}; }}
            #DropIcon {{ background-color: {t['accent_soft']}; color: {t['accent_hover']}; font-size: 20px; font-weight: bold; border-radius: 24px; }}
            #DropTitle {{ font-size: 16px; font-weight: 700; color: #ffffff; }}
            #DropSub {{ font-size: 12px; color: #a1a1b5; }}
            #Card, #HistoryCard {{ background-color: {t['card']}; border: 1px solid {t['border']}; border-radius: 10px; }}
            #HistoryCard:hover {{ border: 1px solid {t['drop_border']}; }}
            #PrimaryBtn {{ background-color: {t['accent']}; color: {btn_text}; border: none; border-radius: 8px; padding: 8px 14px; font-size: 12px; font-weight: 600; }}
            #PrimaryBtn:hover {{ background-color: {t['accent_hover']}; }}
            #PrimaryBtn:disabled {{ background-color: #3f3f4e; color: #888; }}
            #GhostBtn {{ background: transparent; color: #a1a1b5; border: 1px solid {t['border']}; border-radius: 7px; padding: 6px 12px; font-size: 12px; }}
            #GhostBtn:hover {{ color: #ffffff; border-color: {t['accent']}; }}
            #FormatPill {{ background-color: {t['bg']}; color: #c4c4d4; border: 1px solid {t['border']}; border-radius: 7px; padding: 6px 12px; font-size: 12px; font-weight: 600; }}
            #FormatPill:checked {{ background-color: {t['accent']}; color: {btn_text}; border-color: {t['accent']}; }}
            #IconBtn {{ background: transparent; color: #9ca3af; border: none; font-size: 14px; padding: 4px 8px; border-radius: 6px; }}
            #IconBtn:hover {{ background-color: {t['border']}; color: #ffffff; }}
            QLineEdit, QComboBox {{ background-color: {t['bg']}; color: #f4f4f5; border: 1px solid {t['border']}; border-radius: 8px; padding: 7px 10px; font-size: 13px; }}
            QProgressBar {{ background-color: {t['bg']}; border-radius: 3px; }}
            QProgressBar::chunk {{ background-color: {t['accent']}; border-radius: 3px; }}
            QScrollArea {{ background: transparent; }}
            QCheckBox {{ color: #e4e4e7; font-size: 12px; }}
        """)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    args = sys.argv[1:]
    if "--donut" in args:
        idx = args.index("--donut")
        target_file = args[idx + 1] if idx + 1 < len(args) else ""
        if target_file and os.path.isfile(target_file) and not os.path.islink(target_file):
            donut = DonutWheelOverlay(target_file)
            holder = []
            def _open_main(fp):
                w = BeeConvertWindow()
                w.on_files_added([fp])
                w.show()
                holder.append(w)
            donut.open_full_app.connect(_open_main)
            donut.show()
            sys.exit(app.exec())
    win = BeeConvertWindow()
    win.show()
    cli_files = [p for p in args if os.path.isfile(p) and not os.path.islink(p)]
    if cli_files:
        win.on_files_added(cli_files)
    sys.exit(app.exec())
