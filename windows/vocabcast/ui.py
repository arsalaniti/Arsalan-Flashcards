from __future__ import annotations

from datetime import datetime
import re
from pathlib import Path

from fsrs import Scheduler
from PySide6.QtCore import QLocale, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QSpinBox,
    QToolButton,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTableView,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .config import ASSETS, FSRS_VERSION
from . import __version__
from .dialogs import CandidateEditor, CardEditor
from .draft_review import DraftReviewDialog
from .domain import LEVELS, UserError, merge_candidates
from .cardview import card_html, morphology_html, quick_answer
from .enrichment import Enricher
from .exporting import export_anki, export_package
from .models import hardware
from .localization import font_scale, language, set_language, stylesheet, tr
from .pipeline import Pipeline
from .tablemodels import CandidateModel, CandidateProxy, DeckModel, LibraryModel
from .ui_icons import source_icon
from .workers import Task


def label(text, name=None, wrap=True):
    result = QLabel(tr(text))
    result.setTextFormat(Qt.TextFormat.PlainText)
    if name:
        result.setObjectName(name)
    result.setWordWrap(wrap)
    return result


def button(text, action=None, primary=False):
    result = QPushButton(tr(text))
    if primary:
        result.setObjectName("primary")
    if action:
        result.clicked.connect(action)
    return result


VIDEO = {".mp4", ".mkv", ".mov", ".webm"}
AUDIO = {".mp3", ".wav", ".m4a", ".flac", ".ogg"}
TRANSCRIPT = {".txt", ".srt", ".vtt"}


class DropBox(QGroupBox):
    dropped = Signal(str)

    def __init__(self, title, extensions, parent=None):
        super().__init__(title, parent)
        self.extensions = extensions
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and any(
            Path(u.toLocalFile()).suffix.lower() in self.extensions for u in event.mimeData().urls()
        ):
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in self.extensions:
                self.dropped.emit(url.toLocalFile())
                event.acceptProposedAction()
                break


class MainWindow(QMainWindow):
    def __init__(self, pipeline: Pipeline, *, interactive=True):
        super().__init__()
        self.pipeline = pipeline
        self.store = pipeline.store
        self.interactive = interactive
        self.task = None
        self.jid = None
        self.deck_filter = None
        self.current_card = None
        self.closing_after_cancel = False
        self.tts = None
        self.setObjectName("windowsVocabCast")
        self.resize(1280, 800)
        self.setMinimumSize(960, 650)
        selected_language = self.store.get_setting("language", "fa")
        set_language(selected_language if selected_language in ("fa", "en") else "fa")
        self.build_shell()
        self.dashboard_timer = QTimer(self)
        self.dashboard_timer.setInterval(60000)
        self.dashboard_timer.timeout.connect(self.refresh)
        self.dashboard_timer.start()

    def build_shell(self):
        self.setWindowTitle("VocabCast")
        QApplication.instance().setLayoutDirection(Qt.RightToLeft if language() == "fa" else Qt.LeftToRight)
        self.setLayoutDirection(Qt.RightToLeft if language() == "fa" else Qt.LeftToRight)
        self.apply_font()
        palette = QApplication.palette()
        for role, color in (
            (QPalette.ColorRole.Window, "#191820"), (QPalette.ColorRole.WindowText, "#EEEAF6"),
            (QPalette.ColorRole.Base, "#22202A"), (QPalette.ColorRole.AlternateBase, "#262330"),
            (QPalette.ColorRole.Text, "#EEEAF6"), (QPalette.ColorRole.Button, "#29262F"),
            (QPalette.ColorRole.ButtonText, "#EEEAF6"), (QPalette.ColorRole.Highlight, "#69469B"),
            (QPalette.ColorRole.HighlightedText, "#FFFFFF"), (QPalette.ColorRole.Link, "#C89BF5"),
        ):
            palette.setColor(role, QColor(color))
        QApplication.setPalette(palette)
        shell = QWidget()
        shell.setObjectName("shell")
        self.setCentralWidget(shell)
        outer = QHBoxLayout(shell)
        if language() == "en":
            outer.setDirection(QHBoxLayout.Direction.RightToLeft)
        outer.setContentsMargins(22, 22, 22, 22)
        outer.setSpacing(24)
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setMinimumWidth(166)
        self.sidebar = sidebar
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(16, 28, 16, 20)
        side.setSpacing(12)
        brand = label("VocabCast", "brand", wrap=False)
        brand.setLayoutDirection(Qt.LeftToRight)
        logo = QLabel()
        logo.setPixmap(QIcon(str(ASSETS / "icon.png")).pixmap(27, 27))
        identity = QHBoxLayout()
        identity.addWidget(logo)
        identity.addWidget(brand, 1)
        side.addLayout(identity)
        side.addSpacing(10)
        self.nav = QButtonGroup(sidebar)
        self.nav_buttons = {}
        for i, title in [
            (0, "خانه"), (2, "کتابخانه"), (3, "مرور امروز"),
            (5, "آمار و پیشرفت"), (4, "تنظیمات"),
        ]:
            control = button(title)
            control.setObjectName("nav")
            control.setProperty("english", language() == "en")
            control.setCheckable(True)
            self.nav.addButton(control, i)
            side.addWidget(control)
            self.nav_buttons[i] = control
        side.addStretch(1)
        guides = QFrame()
        guides.setObjectName("card")
        guide = QVBoxLayout(guides)
        guide.addWidget(label("راهنمای سریع", "levelTag"))
        guide.addWidget(label("۱. منبع را اضافه کن.\n۲. حداقل سطح را تعیین کن.\n۳. بسته را بساز.\n۴. مرور یا خروجی Anki.", "subtitle"))
        guide.addWidget(button("راهنمای کامل", self.show_help))
        side.addWidget(guides)
        side.addWidget(label(__version__, "subtitle"))
        outer.addWidget(sidebar)
        main = QVBoxLayout()
        main.setSpacing(15)
        outer.addLayout(main, 1)
        self.heading = label("افزودن منبع", "title")
        main.addWidget(self.heading)
        self.stats_label = label("", "subtitle")
        main.addWidget(self.stats_label)
        self.stack = QStackedWidget()
        main.addWidget(self.stack, 1)
        self.build_import()
        self.build_preview()
        self.build_library()
        self.build_review()
        self.build_settings()
        self.build_progress()
        status = QFrame()
        status.setObjectName("card")
        status_layout = QVBoxLayout(status)
        status_row = QHBoxLayout()
        self.status_label = label("آماده برای شروع", "subtitle")
        status_row.addWidget(self.status_label, 1)
        self.cancel_button = button("توقف امن", self.cancel_task)
        self.cancel_button.hide()
        status_row.addWidget(self.cancel_button)
        status_layout.addLayout(status_row)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.hide()
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        status_layout.addWidget(self.progress)
        main.addWidget(status)
        self.nav.idClicked.connect(self.show_page)
        self.apply_font()
        self.show_page(0)
        self.refresh()

    def apply_font(self, scale=None):
        current = font_scale(self.store.get_setting("font_scale", 100) if scale is None else scale)
        self.setStyleSheet(stylesheet(current))
        for name in ("preview_table", "library_table", "deck_table"):
            if table := getattr(self, name, None):
                table.verticalHeader().setDefaultSectionSize(round(40 * current / 100))
        if scale is not None:
            self.store.set_setting("font_scale", current)

    def change_language(self, index):
        active = self.language_combo.itemData(index)
        if active == language():
            return
        if not self.available():
            self.language_combo.blockSignals(True)
            self.language_combo.setCurrentIndex(self.language_combo.findData(language()))
            self.language_combo.blockSignals(False)
            return
        import_values = self.source_title.text(), self.minimum.currentText(), self.include_unknown.isChecked(), self.subtitle_path.text()
        selected_deck = self.deck_combo.currentData()
        search = self.preview_search.text()
        library_search = self.library_search.text()
        self.persist_preview_title()
        set_language(active)
        self.store.set_setting("language", active)
        self.build_shell()
        name, minimum, unknown, subtitle = import_values
        self.source_title.setText(name)
        self.minimum.setCurrentText(minimum)
        self.include_unknown.setChecked(unknown)
        self.subtitle_path.setText(subtitle)
        self.refresh_library()
        self.deck_combo.setCurrentIndex(max(0, self.deck_combo.findData(selected_deck)))
        self.library_search.setText(library_search)
        if self.jid and self.store.job(self.jid)["stage"] == "preview":
            self.load_preview(self.jid)
            self.preview_search.setText(search)
        self.show_page(4)

    def first_run(self):
        if not self.interactive or self.store.get_setting("onboarding_done", False):
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("به VocabCast خوش آمدی"))
        dialog.resize(560, 400)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("شروع یادگیری از فایل‌های خودت", "title"))
        layout.addWidget(
            label(
                "برای متن و زیرنویس می‌توانی همین الان شروع کنی. برای صدا و ترجمه، مدل‌های رایگان را از تنظیمات دریافت کن؛ ابزار جداگانه نصب نمی‌شود."
            )
        )
        size = sum(self.pipeline.models.size(k) for k in ("whisper-tiny", "translate-hplt")) / 1024**2
        layout.addWidget(
            label(
                tr("دانلود مدل‌های پیشنهادی در مجموع {size} MiB است. پردازش فایل‌ها روی دستگاه انجام می‌شود.",
                   size=round(size))
            )
        )
        layout.addWidget(
            label(
                "از یک فایل کوتاه شروع کن و معنی‌ها را در پیش‌نمایش بازبینی کن؛ تا تأیید تو هیچ کارتی ذخیره نمی‌شود.",
                "notice",
            )
        )

        def finish(settings):
            self.store.set_setting("onboarding_done", True)
            dialog.accept()
            self.show_page(4 if settings else 0)

        layout.addWidget(button("راه‌اندازی مدل‌ها", lambda: finish(True), True))
        layout.addWidget(button("فعلاً با متن شروع می‌کنم", lambda: finish(False)))
        dialog.exec()

    def scroll_page(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        body.setObjectName("page")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(16)
        scroll.setWidget(body)
        self.stack.addWidget(scroll)
        return body, layout

    def build_import(self):
        body, layout = self.scroll_page()
        self.import_body = body
        layout.addWidget(label("لینک، ویدیو یا صدا را وارد کن تا واژه‌ها استخراج شوند.", "subtitle"))
        grid = QHBoxLayout()
        for kind, title, description, action in [
            ("link", "لینک آنلاین", "زیرنویس عمومی · RSS · لینک مستقیم", self.open_url),
            ("video", "فایل ویدیو", "MP4 · MKV · MOV · WEBM", lambda: self.pick_media("video")),
            ("audio", "فایل صوتی", "MP3 · WAV · M4A · FLAC", lambda: self.pick_media("audio")),
        ]:
            tile = QFrame()
            tile.setObjectName("sourceOption")
            tile_layout = QVBoxLayout(tile)
            tile_layout.setContentsMargins(12, 13, 12, 12)
            control = button(title, action)
            control.setIcon(source_icon(kind))
            control.setIconSize(QSize(34, 34))
            control.setMinimumHeight(50)
            tile_layout.addWidget(control)
            hint = label(description, "subtitle")
            hint.setAlignment(Qt.AlignCenter)
            tile_layout.addWidget(hint)
            grid.addWidget(tile, 1)
        layout.addLayout(grid)

        drop = DropBox("", VIDEO | AUDIO | TRANSCRIPT)
        drop.setObjectName("drop")
        drop.dropped.connect(self.import_dropped)
        self.import_drop = drop
        box = QVBoxLayout(drop)
        drop_text = label("فایل خود را به اینجا بکش و رها کن", "metric")
        drop_text.setAlignment(Qt.AlignCenter)
        box.addWidget(drop_text)
        choose = button("یا فایل را انتخاب کن", self.pick_any_file)
        box.addWidget(choose, alignment=Qt.AlignCenter)
        layout.addWidget(drop)
        extras = QHBoxLayout()
        extras.addWidget(button("ورود متن یا زیرنویس", self.pick_transcript))
        extras.addWidget(button("آزمایش با متن نمونه", self.import_demo))
        self.go_preview = button("بازگشت به پیش‌نمایش", lambda: self.show_page(1))
        self.go_preview.hide()
        extras.addWidget(self.go_preview)
        extras.addStretch()
        layout.addLayout(extras)

        self.last_deck = button("هنوز بسته‌ای ساخته نشده است", self.open_last_deck)
        recent = QVBoxLayout()
        recent.addWidget(label("آخرین منبع", "metric"))
        recent.addWidget(self.last_deck)
        layout.addLayout(recent)

        fold = QToolButton()
        fold.setText(tr("تنظیمات منبع و پردازش‌های قابل ادامه"))
        fold.setCheckable(True)
        fold.setArrowType(Qt.ArrowType.RightArrow)
        fold.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        layout.addWidget(fold)
        options = QWidget()
        option_layout = QVBoxLayout(options)
        option_layout.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        option_layout.addLayout(form)
        self.source_title = QLineEdit()
        self.source_title.setPlaceholderText(tr("اختیاری؛ عنوان فایل یا لینک استفاده می‌شود"))
        form.addRow(tr("نام بسته"), self.source_title)
        filter_row = QHBoxLayout()
        self.minimum = QComboBox()
        self.minimum.addItems(LEVELS)
        self.minimum.setCurrentText(self.store.get_setting("minimum", "B1"))
        self.minimum.setLayoutDirection(Qt.LeftToRight)
        self.include_unknown = QCheckBox(tr("واژه‌های بدون سطح هم اضافه شوند"))
        self.include_unknown.setChecked(self.store.get_setting("include_unknown", False))
        filter_row.addWidget(self.minimum)
        filter_row.addWidget(self.include_unknown)
        filter_row.addStretch()
        form.addRow(tr("حداقل سطح CEFR"), filter_row)
        sub_row = QHBoxLayout()
        self.subtitle_path = QLineEdit()
        self.subtitle_path.setReadOnly(True)
        self.subtitle_path.setPlaceholderText(tr("اختیاری؛ زیرنویس انگلیسی همین رسانه"))
        sub_row.addWidget(self.subtitle_path, 1)
        sub_row.addWidget(button("انتخاب", self.pick_subtitle))
        sub_row.addWidget(button("پاک کردن", self.subtitle_path.clear))
        form.addRow(tr("متن همراه فایل"), sub_row)
        self.pending = QComboBox()
        pending_row = QHBoxLayout()
        pending_row.addWidget(self.pending, 1)
        pending_row.addWidget(button("ادامه", self.resume_job))
        pending_row.addWidget(button("حذف پردازش", self.discard_job))
        form.addRow(tr("پردازش‌های قابل ادامه"), pending_row)
        layout.addWidget(options)
        self.import_options = options
        self.import_fold = fold
        options.hide()
        fold.toggled.connect(options.setVisible)
        fold.toggled.connect(lambda opened: fold.setArrowType(
            Qt.ArrowType.DownArrow if opened else Qt.ArrowType.RightArrow
        ))
        layout.addStretch()

    def open_url(self):
        if not self.available():
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("لینک آنلاین"))
        dialog.setMinimumWidth(490)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("زیرنویس عمومی · RSS · لینک مستقیم", "subtitle"))
        self.url = QLineEdit()
        self.url.setLayoutDirection(Qt.LeftToRight)
        self.url.setPlaceholderText("https://…")
        layout.addWidget(self.url)
        self.rights = QCheckBox(tr("اجازهٔ استفاده از این محتوای عمومی را دارم"))
        layout.addWidget(self.rights)
        confirm = button("آماده‌سازی لینک", dialog.accept, True)
        confirm.setEnabled(False)
        self.rights.toggled.connect(confirm.setEnabled)
        layout.addWidget(confirm)
        layout.addWidget(button("انصراف", dialog.reject))
        if dialog.exec() == QDialog.Accepted:
            self.import_url()

    def pick_any_file(self):
        extensions = " ".join(f"*{ext}" for ext in sorted(VIDEO | AUDIO | TRANSCRIPT))
        path, _ = QFileDialog.getOpenFileName(self, tr("انتخاب فایل"), "", f"VocabCast ({extensions})")
        if path:
            self.import_dropped(path)

    def import_dropped(self, path):
        if Path(path).suffix.lower() in TRANSCRIPT:
            self.create_job({"kind": "transcript", "path": path}, Path(path).stem)
        elif Path(path).suffix.lower() in (VIDEO | AUDIO):
            self.import_file(path)

    def open_last_deck(self):
        decks = self.store.decks()
        if decks:
            self.show_page(2)
            self.deck_combo.setCurrentIndex(self.deck_combo.findData(decks[0]["id"]))

    def build_preview(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.stack.addWidget(page)
        layout.addWidget(
            label(
                "همهٔ واژه‌های سطح انتخابی و بالاتر آمادهٔ ورود به بسته‌اند. دوبار کلیک برای اصلاح؛ تیک فقط برای کنار گذاشتن است.",
                "notice",
            )
        )
        self.preview_title = QLineEdit()
        self.preview_title.editingFinished.connect(self.persist_preview_title)
        layout.addWidget(self.preview_title)
        filters = QHBoxLayout()
        self.preview_search = QLineEdit()
        self.preview_search.setPlaceholderText(tr("جست‌وجو در واژه‌ها و تعریف‌ها…"))
        filters.addWidget(self.preview_search, 1)
        self.preview_minimum = QComboBox()
        self.preview_minimum.addItems(LEVELS)
        filters.addWidget(self.preview_minimum)
        self.preview_unknown = QCheckBox(tr("بدون سطح"))
        filters.addWidget(self.preview_unknown)
        filters.addWidget(button("اعمال سطح", self.refilter))
        layout.addLayout(filters)
        self.preview_count = label("هنوز منبعی پردازش نشده.", "subtitle")
        layout.addWidget(self.preview_count)
        self.translation_setup = button("دانلود مدل برای ترجمهٔ کامل‌تر", lambda: self.show_page(4))
        self.translation_setup.hide()
        layout.addWidget(self.translation_setup, alignment=Qt.AlignLeading)
        self.candidate_model = CandidateModel()
        self.proxy = CandidateProxy()
        self.proxy.setSourceModel(self.candidate_model)
        self.preview_table = QTableView()
        self.preview_table.setModel(self.proxy)
        self.preview_table.setSortingEnabled(True)
        self.preview_table.setAlternatingRowColors(True)
        self.preview_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.preview_table.verticalHeader().hide()
        self.preview_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        self.preview_table.setWordWrap(False)
        self.preview_table.verticalHeader().setDefaultSectionSize(40)
        self.preview_table.setColumnWidth(0, 63)
        self.preview_table.setColumnWidth(1, 155)
        self.preview_table.setColumnWidth(2, 86)
        self.preview_table.setColumnWidth(3, 203)
        self.preview_table.setColumnWidth(4, 62)
        self.preview_table.doubleClicked.connect(self.edit_candidate)
        layout.addWidget(self.preview_table, 1)
        actions = QHBoxLayout()
        actions.addWidget(button("بازگشت", lambda: self.show_page(0)))
        actions.addWidget(button("انتخاب همه", self.select_all))
        self.exclude_results = button("حذف نتایج جست‌وجو از بسته", lambda: self.select_visible(False))
        self.exclude_results.hide()
        self.preview_search.textChanged.connect(lambda value: self.exclude_results.setVisible(bool(value.strip())))
        actions.addWidget(self.exclude_results)
        actions.addStretch()
        self.generate_button = button("ساخت بستهٔ فلش‌کارت", self.confirm_generate, True)
        self.generate_button.setEnabled(False)
        actions.insertWidget(0, self.generate_button)
        layout.addLayout(actions)
        self.preview_search.textChanged.connect(self.proxy.setFilterFixedString)
        self.candidate_model.dataChanged.connect(self.preview_changed)
        self.preview_minimum.currentIndexChanged.connect(self.preview_filter_changed)
        self.preview_unknown.toggled.connect(self.preview_filter_changed)

    def build_library(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.stack.addWidget(page)
        top = QHBoxLayout()
        self.deck_combo = QComboBox()
        self.deck_combo.currentIndexChanged.connect(self.filter_library)
        top.addWidget(self.deck_combo, 1)
        top.addWidget(button("نام و دستهٔ مجموعه", self.edit_deck))
        top.addWidget(button("دستهٔ جدید", self.add_category))
        self.export_button = button("خروجی Anki برای این بسته", self.export, True)
        top.addWidget(self.export_button)
        layout.addLayout(top)
        self.category_combo = QComboBox()
        self.category_combo.addItem(tr("همهٔ دسته‌ها"), None)
        self.category_combo.currentIndexChanged.connect(self.filter_library)
        layout.addWidget(self.category_combo)
        self.library_search = QLineEdit()
        self.library_search.setPlaceholderText(tr("جست‌وجو در واژه‌ها، معنی فارسی و متن منبع…"))
        layout.addWidget(self.library_search)
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(250)
        self.library_search.textChanged.connect(lambda: self.search_timer.start())
        self.search_timer.timeout.connect(self.filter_library)
        self.library_model = LibraryModel()
        self.library_table = QTableView()
        self.library_table.setModel(self.library_model)
        self.library_table.setAlternatingRowColors(True)
        self.library_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.library_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.library_table.verticalHeader().hide()
        self.library_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.library_table.setColumnWidth(0, 180)
        self.library_table.setColumnWidth(2, 80)
        self.library_table.setColumnWidth(3, 220)
        self.library_table.doubleClicked.connect(self.view_card)
        self.library_table.verticalHeader().setDefaultSectionSize(39)
        self.deck_model = DeckModel()
        self.deck_table = QTableView()
        self.deck_table.setModel(self.deck_model)
        self.deck_table.setAlternatingRowColors(True)
        self.deck_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.deck_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.deck_table.verticalHeader().hide()
        self.deck_table.verticalHeader().setDefaultSectionSize(44)
        self.deck_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.deck_table.setColumnWidth(1, 146)
        self.deck_table.setColumnWidth(2, 110)
        self.deck_table.setColumnWidth(3, 156)
        self.deck_table.doubleClicked.connect(self.open_deck)
        self.deck_table.selectionModel().currentChanged.connect(lambda *_: self.update_export_button())
        self.library_pages = QStackedWidget()
        self.library_pages.addWidget(self.deck_table)
        self.library_pages.addWidget(self.library_table)
        layout.addWidget(self.library_pages, 1)
        actions = QHBoxLayout()
        self.open_deck_button = button("باز کردن بسته", self.open_deck)
        actions.addWidget(self.open_deck_button)
        self.card_actions = [
            button("نمایش کارت", self.view_card), button("ویرایش معنی‌ها", self.edit_card),
            button("بلدم / بازگشت به یادگیری", self.toggle_known),
        ]
        for control in self.card_actions:
            actions.addWidget(control)
        actions.addStretch()
        self.library_count = label("", "subtitle")
        actions.addWidget(self.library_count)
        layout.addLayout(actions)

    def build_review(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.stack.addWidget(page)
        row = QHBoxLayout()
        self.review_status = label("", "subtitle")
        row.addWidget(self.review_status, 1)
        row.addWidget(button("تازه‌سازی صف", self.load_review))
        layout.addLayout(row)
        self.review_front = QFrame()
        self.review_front.setObjectName("reviewCard")
        front_layout = QVBoxLayout(self.review_front)
        front_layout.setContentsMargins(25, 20, 25, 20)
        self.review_level = label("", "levelTag")
        self.review_level.setLayoutDirection(Qt.LeftToRight)
        front_layout.addWidget(self.review_level, alignment=Qt.AlignLeft)
        front_layout.addStretch()
        self.review_word = label("آمادهٔ مرور؟", "hero")
        self.review_word.setAlignment(Qt.AlignCenter)
        self.review_word.setLayoutDirection(Qt.LeftToRight)
        front_layout.addWidget(self.review_word)
        self.review_ipa = label("", "subtitle")
        self.review_ipa.setAlignment(Qt.AlignCenter)
        self.review_ipa.setLayoutDirection(Qt.LeftToRight)
        front_layout.addWidget(self.review_ipa)
        self.review_answer = label("", "answer")
        self.review_answer.setAlignment(Qt.AlignCenter)
        self.review_answer.setLayoutDirection(Qt.RightToLeft)
        self.review_answer.hide()
        front_layout.addSpacing(9)
        front_layout.addWidget(self.review_answer)
        self.answer_note = label("", "subtitle")
        self.answer_note.setAlignment(Qt.AlignCenter)
        self.answer_note.hide()
        front_layout.addWidget(self.answer_note)
        front_layout.addStretch()
        self.speak_button = button("شنیدن تلفظ", self.speak)
        front_layout.addWidget(self.speak_button, alignment=Qt.AlignCenter)
        layout.addWidget(self.review_front, 1)
        row = QHBoxLayout()
        self.reveal_button = button("پاسخ", self.reveal, True)
        self.detail_button = button("محتوا", self.review_details)
        self.structure_button = button("ساخت واژه", self.review_structure)
        for control in (self.reveal_button, self.detail_button, self.structure_button):
            row.addWidget(control, 1)
        layout.addLayout(row)
        ratings = QHBoxLayout()
        self.rating_buttons = []
        for rating, title in enumerate(("دوباره", "سخت", "خوب", "آسان"), 1):
            control = button(title, lambda checked=False, r=rating: self.rate(r))
            control.setObjectName(f"rating{rating}")
            control.setEnabled(False)
            ratings.addWidget(control)
            self.rating_buttons.append(control)
        ratings.addWidget(button("این واژه را بلدم", self.review_known))
        layout.addLayout(ratings)

    def build_progress(self):
        _, layout = self.scroll_page()
        self.progress_text = label("", "notice")
        layout.addWidget(self.progress_text)
        layout.addStretch()

    def build_settings(self):
        body, layout = self.scroll_page()
        layout.addWidget(
            label(
                "مدل‌ها فقط یک‌بار و پس از تأیید تو دانلود می‌شوند. رسانهٔ شخصی برای هیچ سرویس ترجمه یا هوش مصنوعی فرستاده نمی‌شود.",
                "notice",
            )
        )
        display = QGroupBox(tr("زبان و اندازهٔ نوشته"))
        display_form = QFormLayout(display)
        self.language_combo = QComboBox()
        self.language_combo.addItem("فارسی", "fa")
        self.language_combo.addItem("English", "en")
        self.language_combo.setCurrentIndex(self.language_combo.findData(language()))
        self.language_combo.currentIndexChanged.connect(self.change_language)
        display_form.addRow(tr("زبان برنامه"), self.language_combo)
        self.font_size = QSpinBox()
        self.font_size.setRange(90, 150)
        self.font_size.setSingleStep(5)
        self.font_size.setSuffix(" %")
        self.font_size.setValue(font_scale(self.store.get_setting("font_scale", 100)))
        self.font_size.valueChanged.connect(self.apply_font)
        display_form.addRow(tr("اندازهٔ نوشته"), self.font_size)
        layout.addWidget(display)
        models = QGroupBox(tr("مدل‌های رایگان محلی"))
        ml = QVBoxLayout(models)
        self.model_labels = {}
        for key, title in [
            ("whisper-tiny", "تبدیل گفتار انگلیسی به متن — Whisper tiny"),
            ("translate-hplt", "مدل تخصصی انگلیسی‌به‌فارسی · HPLT / OPUS"),
            ("translate-en-fa", "مدل دوم برای ترجمه · M2M100"),
        ]:
            row = QHBoxLayout()
            text = label(title + "\n", "subtitle")
            self.model_labels[key] = text
            row.addWidget(text, 1)
            row.addWidget(
                button("دانلود / بررسی و ادامه", lambda checked=False, k=key: self.download_model(k))
            )
            ml.addLayout(row)
        ml.addWidget(
            label(
                "مدل گفتار کوچک برای CPU انتخاب شده و ممکن است واژه‌های تخصصی را اشتباه بشنود. می‌توانی متن یا زیرنویس اصلاح‌شده وارد کنی.",
                "subtitle",
            )
        )
        layout.addWidget(models)
        device = QGroupBox(tr("دستگاه و حریم خصوصی"))
        dl = QVBoxLayout(device)
        self.hardware_label = label("", "subtitle")
        dl.addWidget(self.hardware_label)
        dl.addWidget(
            label(
                "فایل اصلی در محل انتخابی تو می‌ماند. نسخه‌های موقت دریافت‌شده پس از پردازش حذف می‌شوند. برای ادامهٔ پردازش، متن موقت ذخیره می‌شود؛ بعد از ساخت مجموعه فقط جمله‌های مرتبط کارت‌ها می‌مانند.",
                "subtitle",
            )
        )
        layout.addWidget(device)
        backup = QGroupBox(tr("مرور و پشتیبان"))
        bl = QVBoxLayout(backup)
        row = QHBoxLayout()
        row.addWidget(label(tr("FSRS {version} · نگه‌داری هدف", version=FSRS_VERSION)))
        self.retention = QDoubleSpinBox()
        self.retention.setRange(0.7, 0.99)
        self.retention.setSingleStep(0.01)
        self.retention.setValue(Scheduler.from_json(self.store.get_setting("scheduler")).desired_retention)
        row.addWidget(self.retention)
        row.addWidget(button("ذخیرهٔ تنظیم مرور", self.save_retention))
        bl.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(button("تهیهٔ پشتیبان", self.backup))
        row.addWidget(button("بازیابی پشتیبان", self.restore))
        bl.addLayout(row)
        bl.addWidget(
            label(
                "زمان‌ها با UTC ذخیره و در ساعت محلی نمایش داده می‌شوند. خروجی Anki شامل محتوای کارت‌هاست و تاریخچهٔ مرور را منتقل نمی‌کند.",
                "subtitle",
            )
        )
        layout.addWidget(backup)
        layout.addWidget(button("راهنما و محدودیت‌ها", self.show_help))
        layout.addStretch()

    def show_page(self, index):
        self.stack.setCurrentIndex(index)
        self.nav_buttons.get(index, self.nav_buttons[0]).setChecked(True)
        self.heading.setText(tr([
            "افزودن منبع", "پیش‌نمایش واژه‌ها", "کتابخانه", "مرور امروز", "تنظیمات", "آمار و پیشرفت",
        ][index]))
        if index == 0:
            self.go_preview.setVisible(bool(self.jid and self.candidate_model.rows))
        if index == 1:
            self.translation_setup.setVisible(
                not any(self.pipeline.models.ready(k) for k in ("translate-hplt", "translate-en-fa"))
            )
        if index == 2:
            self.refresh_library()
        if index == 3:
            self.load_review()
        if index == 4:
            self.refresh_settings()
        if index == 5:
            self.refresh_progress()

    def error(self, message):
        self.status_label.setText(tr(message))
        if self.interactive:
            QMessageBox.warning(self, "VocabCast", tr(message))

    def available(self):
        if self.task and self.task.isRunning():
            self.error(tr("یک پردازش در حال اجراست؛ صبر کن یا توقف امن را بزن."))
            return False
        return True

    def run_task(self, function):
        if not self.available():
            return
        self.task = Task(function, self)
        self.task.progress.connect(self.on_progress)
        self.task.result.connect(self.on_result)
        self.task.failure.connect(self.on_failure)
        self.task.finished.connect(self.on_task_finished)
        self.cancel_button.show()
        self.progress.show()
        self.import_body.setEnabled(False)
        self.generate_button.setEnabled(False)
        self.stack.widget(1).setEnabled(False)
        self.task.start()

    def on_progress(self, message, fraction):
        self.status_label.setText(tr(message))
        if fraction < 0:
            self.progress.setRange(0, 0)
        else:
            self.progress.setRange(0, 1000)
            self.progress.setValue(int(max(0, min(1, fraction)) * 1000))

    def on_failure(self, message):
        self.status_label.setText(tr(message))
        if self.interactive and not self.closing_after_cancel:
            QMessageBox.warning(self, tr("پردازش متوقف شد"), tr(message))

    def on_task_finished(self):
        self.cancel_button.hide()
        self.progress.hide()
        self.import_body.setEnabled(True)
        self.progress.setRange(0, 1000)
        self.stack.widget(1).setEnabled(True)
        self.generate_button.setEnabled(self.preview_ready())
        self.refresh()
        if self.closing_after_cancel:
            QTimer.singleShot(0, self.close)

    def cancel_task(self):
        if self.task:
            self.task.cancel_event.set()
            self.status_label.setText(tr("در حال توقف امن؛ پردازش جاریِ مدل باید پایان یابد…"))
            self.cancel_button.setEnabled(False)

    def on_result(self, result):
        result = result or {}
        kind = result.get("kind")
        if kind == "preview":
            self.load_preview(result["job_id"])
        elif kind == "draft_review":
            self.status_label.setText(tr("کارت‌ها آماده‌اند؛ معنی‌ها و ترجمه‌ها را پیش از ذخیره بازبینی کن."))
            QTimer.singleShot(0, lambda: self.review_drafts(result["job_id"]))
        elif kind == "completed":
            count = result.get("count")
            pending = result.get("pending_answers", 0)
            self.status_label.setText(tr(
                "بسته با {count} کارت ذخیره شد. {pending} پاسخ نیازمند تکمیل است.",
                count=count, pending=pending,
            ) if count is not None else tr("مجموعه ساخته و ذخیره شد؛ آمادهٔ مرور است."))
            self.jid = None
            self.candidate_model.reset_rows([])
            self.show_page(2)
            self.deck_combo.setCurrentIndex(0)
        elif kind == "episodes":
            episodes = result["episodes"]
            names = [f"{i + 1}. {e['title']}" for i, e in enumerate(episodes)]
            selected, ok = QInputDialog.getItem(self, tr("انتخاب قسمت"), tr("کدام قسمت را می‌خواهی؟"), names, 0, False)
            if ok:
                self.pipeline.select_episode(result["job_id"], episodes[names.index(selected)])
                QTimer.singleShot(0, lambda: self.start_prepare(result["job_id"]))
        elif kind == "model":
            self.status_label.setText(tr("مدل آماده است؛ می‌توانی ورودی را پردازش کنی."))
        self.progress.setRange(0, 1000)
        self.progress.setValue(1000)

    def create_job(self, spec, default_title):
        if not self.available():
            return
        custom = self.source_title.text().strip()
        spec["custom_title"] = bool(custom)
        spec["batch_cards"] = True
        minimum = self.minimum.currentText()
        unknown = self.include_unknown.isChecked()
        self.store.set_setting("minimum", minimum)
        self.store.set_setting("include_unknown", unknown)
        self.jid = self.store.new_job(custom or default_title, spec, minimum, unknown)
        self.candidate_model.reset_rows([])
        self.start_prepare(self.jid)

    def start_prepare(self, jid):
        if self.jid != jid:
            self.candidate_model.reset_rows([])
        self.jid = jid
        self.cancel_button.setEnabled(True)
        self.run_task(lambda **kw: self.pipeline.prepare(jid, **kw))

    def import_url(self):
        from .acquisition import validate_url

        if not self.rights.isChecked():
            self.error(tr("برای دریافت آنلاین، اجازهٔ استفاده از محتوا را تأیید کن."))
            return
        try:
            url = validate_url(self.url.text())
        except UserError as exc:
            self.error(str(exc))
            return
        self.create_job({"kind": "url", "url": url}, "منبع آنلاین")

    def pick_media(self, kind):
        filt = (
            "Video (*.mp4 *.mkv *.mov *.webm)"
            if kind == "video"
            else "Audio (*.mp3 *.wav *.m4a *.ogg *.flac)"
        )
        path, _ = QFileDialog.getOpenFileName(self, tr("انتخاب فایل"), "", filt)
        if path:
            self.import_file(path)

    def import_file(self, path):
        spec = {"kind": "file", "path": str(Path(path).resolve())}
        if self.subtitle_path.text():
            spec["transcript"] = self.subtitle_path.text()
        self.create_job(spec, Path(path).stem)

    def pick_subtitle(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("متن انگلیسی همان رسانه"), "", "Transcript (*.srt *.vtt *.txt)"
        )
        if path:
            self.subtitle_path.setText(path)

    def pick_transcript(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("انتخاب متن انگلیسی"), "", "Transcript (*.srt *.vtt *.txt)"
        )
        if path:
            self.create_job({"kind": "transcript", "path": path}, Path(path).stem)

    def import_demo(self):
        self.create_job(
            {"kind": "transcript", "path": str(ASSETS / "demo.txt")}, "The Psychology of Learning — متن نمونه"
        )

    def resume_job(self):
        jid = self.pending.currentData()
        if jid:
            self.start_prepare(jid)

    def discard_job(self):
        if not self.available():
            return
        jid = self.pending.currentData()
        if not jid:
            return
        self.store.discard_job(jid)
        if self.jid == jid:
            self.jid = None
            self.candidate_model.reset_rows([])
            self.generate_button.setEnabled(False)
        self.refresh()

    def load_preview(self, jid):
        self.jid = jid
        job = self.store.job(jid)
        self.preview_title.setText(job["title"])
        self.applied_filter = (job["minimum"], bool(job["include_unknown"]))
        self.preview_minimum.setCurrentText(job["minimum"])
        self.preview_unknown.setChecked(bool(job["include_unknown"]))
        self.candidate_model.reset_rows(self.store.candidates(jid))
        self.preview_changed()
        self.translation_setup.setVisible(
            not any(self.pipeline.models.ready(k) for k in ("translate-hplt", "translate-en-fa"))
        )
        self.show_page(1)
        self.status_label.setText(tr("پیش‌نمایش کامل شد. انتخاب‌ها را بازبینی و ساخت کارت را تأیید کن."))

    def persist_preview_title(self):
        if self.jid and self.preview_title.text().strip() and self.candidate_model.rows:
            if not self.task or not self.task.isRunning():
                self.store.update_job(self.jid, title=self.preview_title.text().strip())

    def preview_filter_changed(self, *args):
        if not self.jid:
            return
        self.generate_button.setEnabled(self.preview_ready())
        if getattr(self, "applied_filter", None) != self.current_filter():
            self.preview_count.setText(tr("سطح تغییر کرده است. برای دیدن واژه‌های این سطح، «اعمال سطح» را بزن."))

    def current_filter(self):
        return self.preview_minimum.currentText(), self.preview_unknown.isChecked()

    def preview_changed(self, *args):
        rows = self.candidate_model.rows
        included = sum(c.selected for c in rows)
        self.preview_count.setText(tr(
            "{total} واژه · {included} در بسته · {unclear} معنی نیازمند بررسی",
            total=len(rows), included=included,
            unclear=sum(c.ambiguous or not c.extra.get("preview_persian") for c in rows),
        ))
        self.generate_button.setText(tr("ساخت بسته ({count} کارت)", count=included))
        self.generate_button.setEnabled(self.preview_ready())
        if self.jid and not (self.task and self.task.isRunning()):
            self.store.save_candidates(self.jid, rows)

    def preview_ready(self):
        if (not self.jid or not any(c.selected for c in self.candidate_model.rows)
                or (self.task and self.task.isRunning())):
            return False
        job = self.store.job(self.jid)
        return (
            job["stage"] == "preview" and job["state"] == "awaiting_confirmation"
            and self.current_filter() == (job["minimum"], bool(job["include_unknown"]))
        )

    def select_all(self):
        for candidate in self.candidate_model.rows:
            candidate.selected = True
        self.candidate_model.layoutChanged.emit()
        self.preview_changed()

    def select_visible(self, selected):
        for row in range(self.proxy.rowCount()):
            source = self.proxy.mapToSource(self.proxy.index(row, 0))
            self.candidate_model.rows[source.row()].selected = selected
        self.candidate_model.layoutChanged.emit()
        self.preview_changed()

    def edit_candidate(self, index):
        if not self.jid or not self.available():
            return
        source = self.proxy.mapToSource(index)
        candidate = self.candidate_model.rows[source.row()]
        dialog = CandidateEditor(candidate, self.pipeline.lexicon, self)
        if dialog.exec() == QDialog.Accepted:
            dialog.apply()
            if candidate.extra.get("batch_preview"):
                candidate.extra["preview_persian"] = Enricher(self.pipeline.lexicon).preview_meaning(candidate)
            self.candidate_model.reset_rows(merge_candidates(self.candidate_model.rows))
            self.preview_changed()

    def refilter(self):
        if not self.jid:
            return
        jid = self.jid
        minimum = self.preview_minimum.currentText()
        unknown = self.preview_unknown.isChecked()
        self.run_task(lambda **kw: self.pipeline.refilter(jid, minimum, unknown, **kw))

    def confirm_generate(self):
        if not self.jid or not self.available() or not self.preview_ready():
            return
        try:
            self.pipeline.confirm(self.jid, self.candidate_model.rows, self.preview_title.text())
        except UserError as exc:
            self.error(str(exc))
            return
        jid = self.jid
        self.cancel_button.setEnabled(True)
        self.run_task(lambda **kw: self.pipeline.generate(jid, review_before_save=True, **kw))

    def review_drafts(self, jid):
        try:
            dialog = DraftReviewDialog(self.pipeline, jid, self)
            if dialog.exec() == QDialog.Accepted:
                QTimer.singleShot(
                    0,
                    lambda: self.run_task(
                        lambda **kw: self.pipeline.save_reviewed_deck(jid, acknowledged=True, **kw)
                    ),
                )
            else:
                self.status_label.setText(tr("پیش‌نویس کارت‌ها محفوظ است؛ از پردازش‌های ناتمام ادامه بده."))
                self.refresh()
        except UserError as exc:
            self.error(str(exc))

    def refresh(self):
        stats = self.store.stats()
        self.stats_label.setText(tr(
            "{total} واژهٔ یکتا · {due} کارت آمادهٔ مرور · {known} واژهٔ آشنا",
            total=f"{stats['total']:,}", due=f"{stats['due']:,}", known=f"{stats['known']:,}",
        ))
        decks = self.store.decks()
        self.last_deck.setEnabled(bool(decks))
        self.last_deck.setText(
            tr("{title} · {count} کارت", title=decks[0]["title"], count=decks[0]["count"]) if decks
            else tr("هنوز بسته‌ای ساخته نشده است")
        )
        pending_id = self.pending.currentData()
        self.pending.clear()
        states = {
            "pending": "آمادهٔ پردازش",
            "running": "در حال پردازش",
            "failed": "نیازمند تلاش دوباره",
            "cancelled": "متوقف‌شده",
            "interrupted": "ناتمام",
            "awaiting_confirmation": "آمادهٔ انتخاب واژه‌ها",
            "awaiting_card_review": "آمادهٔ بازبینی ترجمهٔ کارت‌ها",
            "awaiting_episode": "منتظر انتخاب قسمت",
        }
        for job in self.store.pending_jobs():
            state = tr(states.get(job["state"], "پردازش ناتمام"))
            self.pending.addItem(f"{job['title']} — {state}", job["id"])
        self.pending.setCurrentIndex(max(0, self.pending.findData(pending_id)))
        if self.stack.currentIndex() == 2:
            self.refresh_library()
        if self.stack.currentIndex() == 4:
            self.refresh_settings()
        if self.stack.currentIndex() == 5:
            self.refresh_progress()

    def refresh_library(self):
        category = self.category_combo.currentData()
        self.category_combo.blockSignals(True)
        self.category_combo.clear()
        self.category_combo.addItem(tr("همهٔ دسته‌ها"), None)
        for c in self.store.categories():
            self.category_combo.addItem(c["name"], c["id"])
        self.category_combo.setCurrentIndex(max(0, self.category_combo.findData(category)))
        self.category_combo.blockSignals(False)
        current = self.deck_combo.currentData()
        self.deck_combo.blockSignals(True)
        self.deck_combo.clear()
        self.deck_combo.addItem(tr("همهٔ مجموعه‌ها"), None)
        for deck in self.store.decks():
            category = f" · {deck['category']}" if deck.get("category") else ""
            self.deck_combo.addItem(f"{deck['title']}  ({deck['count']}){category}", deck["id"])
        index = self.deck_combo.findData(current)
        self.deck_combo.setCurrentIndex(max(0, index))
        self.deck_combo.blockSignals(False)
        self.filter_library()

    def filter_library(self, *args):
        search = self.library_search.text().strip()
        deck, category = self.deck_combo.currentData(), self.category_combo.currentData()
        show_cards = bool(deck or search)
        self.library_pages.setCurrentIndex(int(show_cards))
        self.open_deck_button.setVisible(not show_cards)
        for control in self.card_actions:
            control.setVisible(show_cards)
        if show_cards:
            rows = self.store.library(search, deck, category_id=category)
            self.library_model.reset_rows(rows)
            self.library_count.setText(tr("{count} کارت", count=len(rows)))
        else:
            rows = [
                row for row in self.store.decks()
                if category is None or row["category_id"] == category
            ]
            self.deck_model.reset_rows(rows)
            if rows:
                self.deck_table.selectRow(0)
                self.deck_table.setCurrentIndex(self.deck_model.index(0, 0))
            self.library_count.setText(tr("{count} بسته", count=len(rows)))
        self.update_export_button()

    def selected_deck(self):
        if self.deck_combo.currentData():
            return self.deck_combo.currentData()
        index = self.deck_table.currentIndex()
        if self.library_pages.currentIndex() == 0 and index.isValid():
            return self.deck_model.rows[index.row()]["id"]
        return None

    def update_export_button(self):
        self.export_button.setEnabled(bool(self.selected_deck()))

    def open_deck(self, *args):
        deck = self.selected_deck()
        if deck:
            self.deck_combo.setCurrentIndex(self.deck_combo.findData(deck))

    def selected_library_row(self):
        index = self.library_table.currentIndex()
        if not index.isValid():
            self.error(tr("ابتدا یک واژه را از جدول انتخاب کن."))
            return None
        return self.library_model.rows[index.row()]

    def view_card(self, *args):
        row = self.selected_library_row()
        if row:
            self.show_card_dialog(row["content"])

    def show_card_dialog(self, content, *, structure=False):
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("ساخت واژه" if structure else "محتوای فلش‌کارت"))
        dialog.resize(740, 690)
        layout = QVBoxLayout(dialog)
        browser = QTextBrowser()
        browser.setOpenExternalLinks(False)
        browser.setHtml(morphology_html(content) if structure else card_html(content))
        layout.addWidget(browser)
        actions = QHBoxLayout()
        if not structure:
            actions.addWidget(button("ساخت واژه", lambda: self.show_card_dialog(content, structure=True)))
        actions.addStretch()
        actions.addWidget(button("بستن", dialog.accept))
        layout.addLayout(actions)
        dialog.exec()

    def edit_card(self):
        row = self.selected_library_row()
        if not row:
            return
        dialog = CardEditor(row["content"], self)
        if dialog.exec() == QDialog.Accepted:
            try:
                self.store.edit_card(row["deck_id"], row["id"], dialog.values())
            except UserError as exc:
                self.error(str(exc))
                return
            self.filter_library()

    def toggle_known(self):
        row = self.selected_library_row()
        if row:
            self.store.set_known(row["id"], not bool(row["known"]))
            self.refresh()

    def edit_deck(self):
        did = self.selected_deck()
        if not did:
            self.error(tr("از فهرست بالا یک مجموعهٔ مشخص را انتخاب کن."))
            return
        deck = next(d for d in self.store.decks() if d["id"] == did)
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("نام و دستهٔ مجموعه"))
        dialog.setMinimumWidth(450)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        layout.addLayout(form)
        title = QLineEdit(deck["title"])
        category = QComboBox()
        category.addItem(tr("بدون دسته"), None)
        for c in self.store.categories():
            category.addItem(c["name"], c["id"])
        category.setCurrentIndex(max(0, category.findData(deck["category_id"])))
        form.addRow(tr("نام مجموعه"), title)
        form.addRow(tr("دسته"), category)
        layout.addWidget(button("ذخیره", dialog.accept, True))
        layout.addWidget(button("انصراف", dialog.reject))
        if dialog.exec() == QDialog.Accepted:
            try:
                self.store.edit_deck(did, title.text(), category.currentData())
            except UserError as exc:
                self.error(str(exc))
                return
            self.refresh_library()

    def add_category(self):
        name, ok = QInputDialog.getText(self, tr("دستهٔ جدید"), tr("نام دسته:"))
        if ok:
            try:
                self.store.add_category(name)
                self.refresh_library()
            except UserError as exc:
                self.error(str(exc))

    def export(self):
        did = self.selected_deck()
        if not did:
            self.error(tr("ابتدا یک بسته را انتخاب کن."))
            return
        deck = next(row for row in self.store.decks() if row["id"] == did)
        filename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", deck["title"]).strip(" .") or "VocabCast"
        filters = "Anki Package (*.apkg);;Anki TSV (*.tsv)"
        path, variant = QFileDialog.getSaveFileName(
            self, tr("خروجی Anki"), filename, filters, "Anki Package (*.apkg)"
        )
        if not path:
            return
        target = Path(path)
        ext = target.suffix.lower()
        if ext not in (".tsv", ".apkg"):
            ext = ".tsv" if variant == "Anki TSV (*.tsv)" else ".apkg"
            target = target.with_name(target.name + ext)
        try:
            count = export_package(self.store, target, did) if ext == ".apkg" else export_anki(
                self.store, target, did, named_deck=True
            )
            self.status_label.setText(tr(
                "{count} کارت صادر شد. بسته را در Anki باز کن." if ext == ".apkg" else
                "{count} کارت صادر شد. فایل را در Anki وارد و Front و Back را نگاشت کن.",
                count=count,
            ))
        except OSError:
            self.error(tr("ذخیرهٔ خروجی ممکن نشد. مسیر و فضای دیسک را بررسی کن."))

    def refresh_progress(self):
        stats = self.store.stats()
        daily = self.store.review_dashboard()
        self.progress_text.setText(tr(
            "{total} واژهٔ ذخیره‌شده\n{due} آمادهٔ مرور\n{known} واژهٔ آشنا\n{reviews} مرور امروز",
            total=stats["total"], due=stats["due"], known=stats["known"], reviews=daily["reviews_today"],
        ))

    def load_review(self):
        rows = self.store.library(due_only=True)
        self.current_card = rows[0] if rows else None
        self.review_answer.hide()
        self.answer_note.hide()
        for control in (self.reveal_button, self.detail_button, self.structure_button, self.speak_button):
            control.setEnabled(bool(rows))
        for b in self.rating_buttons:
            b.setEnabled(False)
        daily = self.store.review_dashboard()
        self.review_status.setText(tr(
            "{due} آمادهٔ مرور · {reviews} مرور امروز · {new} جدید",
            due=len(rows), reviews=daily["reviews_today"], new=daily["new"],
        ))
        if self.current_card:
            content = self.current_card["content"]
            self.review_word.setText(content["item"])
            self.review_ipa.setText(content.get("ipa") or tr("تلفظ نوشتاری در دسترس نیست"))
            self.review_level.setText(content.get("level") or tr("نامشخص"))
            self.review_level.show()
        else:
            self.review_word.setText(tr("مرور فعلی تمام شد"))
            self.review_ipa.setText(tr("وقتی کارت دیگری سررسید شود، اینجا می‌بینی."))
            self.review_level.hide()

    def reveal(self):
        if not self.current_card:
            return
        content = self.current_card["content"]
        self.review_answer.setText(quick_answer(content))
        self.review_answer.show()
        if content.get("answer_status") == "suggested":
            self.answer_note.setText(tr("پیشنهاد ترجمهٔ ماشینی"))
            self.answer_note.show()
        for control in self.rating_buttons:
            control.setEnabled(True)
        self.reveal_button.setEnabled(False)

    def review_details(self):
        if self.current_card:
            self.show_card_dialog(self.current_card["content"])

    def review_structure(self):
        if self.current_card:
            self.show_card_dialog(self.current_card["content"], structure=True)

    def rate(self, rating):
        if not self.current_card:
            return
        card = self.current_card
        for b in self.rating_buttons:
            b.setEnabled(False)
        try:
            updated = self.store.rate(card["id"], rating, card["version"])
            local = updated.due.astimezone().strftime("%Y-%m-%d %H:%M")
            self.status_label.setText(tr("مرور ذخیره شد. نوبت بعدی {time}", time=local))
        except UserError as exc:
            self.error(str(exc))
        self.load_review()
        self.refresh()

    def review_known(self):
        if self.current_card:
            self.store.set_known(self.current_card["id"], True)
            self.load_review()
            self.refresh()

    def speak(self):
        if not self.current_card:
            return
        try:
            from PySide6.QtTextToSpeech import QTextToSpeech

            if self.tts is None:
                self.tts = QTextToSpeech(self)
                voices = [
                    v
                    for v in self.tts.availableVoices()
                    if v.locale().language() == QLocale.English
                    and v.locale().territory() == QLocale.UnitedStates
                ]
                if not voices:
                    self.tts = None
                    self.error(
                        tr("صدای انگلیسی آمریکایی روی این دستگاه در دسترس نیست. تلفظ نوشتاری را ببین یا از صدای زبان ویندوز استفاده کن.")
                    )
                    return
                self.tts.setVoice(voices[0])
            self.tts.say(self.current_card["content"]["item"])
        except Exception:
            self.error(tr("پخش تلفظ روی این دستگاه در دسترس نیست."))

    def refresh_settings(self):
        for key, control in self.model_labels.items():
            size = self.pipeline.models.size(key) / 1024**2
            title = {"whisper-tiny": "Whisper tiny", "translate-hplt": "HPLT / OPUS", "translate-en-fa": "M2M100"}[key]
            ready = tr("آماده" if self.pipeline.models.ready(key) else "دریافت نشده / ناقص")
            control.setText(f"{title} — {size:.1f} MiB — {ready}")
        info = hardware(self.pipeline.paths.root)
        self.hardware_label.setText(tr(
            "CPU: {cpu} · {cores} هسته\nRAM: {ram} GiB آزاد از {total} GiB\nفضای آزاد: {disk} GiB · پردازش CPU int8",
            cpu=info["cpu"], cores=info["cores"], ram=f"{info['ram_available'] / 1024**3:.1f}",
            total=f"{info['ram_total'] / 1024**3:.1f}", disk=f"{info['disk_free'] / 1024**3:.1f}",
        ) + ("\n" + tr("RAM آزاد کم است. با یک رشته پردازش می‌شود.") if info["memory_warning"] else ""))

    def download_model(self, key):
        if not self.available():
            return
        size = self.pipeline.models.size(key) / 1024**2
        answer = QMessageBox.question(
            self, tr("اجازهٔ دانلود مدل رایگان"),
            tr("حجم دانلود {model} حدود {size} MiB است. مدل‌ها از Hugging Face دریافت می‌شوند. "
               "متن و رسانهٔ تو در دانلود فرستاده نمی‌شود. در صورت قطعی، دانلود قابل ادامه است.",
               model=key, size=f"{size:.1f}") + ("\n" + tr(
                    "مدل تخصصی پس از دانلود حدود ۱۲۰ MiB فضای اضافه برای آماده‌سازی نیاز دارد."
                ) if key == "translate-hplt" else ""),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self.cancel_button.setEnabled(True)

        def install(**kwargs):
            self.pipeline.models.install(key, consent=True, **kwargs)
            return {"kind": "model"}

        self.run_task(install)

    def save_retention(self):
        scheduler = Scheduler.from_json(self.store.get_setting("scheduler"))
        scheduler.desired_retention = self.retention.value()
        self.store.set_setting("scheduler", scheduler.to_json())
        self.status_label.setText(tr("تنظیم مرور ذخیره شد؛ در زمان‌بندی مرورهای بعدی اعمال می‌شود."))

    def backup(self):
        if not self.available():
            return
        name = "VocabCast-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".sqlite3"
        path, _ = QFileDialog.getSaveFileName(self, tr("ذخیرهٔ پشتیبان"), name, "SQLite backup (*.sqlite3)")
        if path:
            try:
                self.store.backup(Path(path))
                self.status_label.setText(tr("پشتیبان شامل کارت‌ها، دسته‌ها، تنظیمات و تاریخچهٔ مرور ذخیره شد."))
            except (OSError, UserError) as exc:
                self.error(str(exc))

    def restore(self):
        if not self.available():
            return
        path, _ = QFileDialog.getOpenFileName(self, tr("انتخاب پشتیبان"), "", "SQLite backup (*.sqlite3)")
        if not path:
            return
        answer = QMessageBox.question(
            self,
            tr("بازیابی پشتیبان"),
            tr("اطلاعات فعلی با پشتیبان جایگزین می‌شود. قبل از آن یک نسخهٔ ایمنی ذخیره می‌شود. ادامه می‌دهی؟"),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        try:
            safety = self.pipeline.paths.backups / (
                "before-restore-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".sqlite3"
            )
            self.store.backup(safety)
            self.store.restore(Path(path))
            self.store.recover_jobs()
            self.jid = None
            self.candidate_model.reset_rows([])
            self.refresh()
            self.load_review()
            self.status_label.setText(tr("پشتیبان بازیابی شد؛ پیشرفت مرور هم برگشت."))
        except (OSError, UserError) as exc:
            self.error(str(exc))

    def show_help(self):
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("راهنمای VocabCast"))
        dialog.resize(800, 720)
        layout = QVBoxLayout(dialog)
        browser = QTextBrowser()
        browser.setOpenExternalLinks(False)
        browser.setMarkdown((ASSETS / f"help-{language()}.md").read_text(encoding="utf8"))
        layout.addWidget(browser)
        layout.addWidget(button("بستن", dialog.accept))
        dialog.exec()

    def closeEvent(self, event):
        if self.task and self.task.isRunning():
            self.closing_after_cancel = True
            self.cancel_task()
            event.ignore()
            return
        if self.jid and self.candidate_model.rows:
            self.store.save_candidates(self.jid, self.candidate_model.rows)
        event.accept()
