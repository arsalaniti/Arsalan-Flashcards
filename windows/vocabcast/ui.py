from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fsrs import Scheduler
from PySide6.QtCore import QLocale, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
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
from .domain import UserError, merge_candidates
from .exporting import card_html, export_anki
from .models import hardware
from .localization import tr
from .pipeline import Pipeline
from .tablemodels import CandidateModel, CandidateProxy, LibraryModel
from .workers import Task


def label(text, name=None, wrap=True):
    result = QLabel(tr(text))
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
        self.setWindowTitle("VocabCast — یادگیری از محتوای واقعی")
        self.resize(1320, 900)
        self.setMinimumSize(920, 640)
        self.setLayoutDirection(Qt.RightToLeft)
        shell = QWidget()
        shell.setObjectName("shell")
        self.setCentralWidget(shell)
        outer = QHBoxLayout(shell)
        outer.setContentsMargins(22, 22, 22, 22)
        outer.setSpacing(24)
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(190)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(16, 28, 16, 20)
        side.setSpacing(12)
        brand = label("VocabCast", "brand")
        brand.setLayoutDirection(Qt.LeftToRight)
        side.addWidget(brand)
        side.addWidget(label("از شنیدن، تا به خاطر سپردن", "subtitle"))
        side.addSpacing(25)
        self.nav = QButtonGroup(self)
        self.nav_buttons = []
        for i, title in enumerate(
            ["شروع و منابع", "پیش‌نمایش واژه‌ها", "مجموعه‌های من", "مرور امروز", "تنظیمات"]
        ):
            control = button(title)
            control.setObjectName("nav")
            control.setCheckable(True)
            self.nav.addButton(control, i)
            side.addWidget(control)
            self.nav_buttons.append(control)
        side.addStretch(1)
        side.addWidget(label("محلی و خصوصی\nبدون اشتراک و هزینهٔ استفاده", "subtitle"))
        side.addWidget(label(f"نسخهٔ آزمایشی {__version__}\nWindows first", "subtitle"))
        outer.addWidget(sidebar)
        main = QVBoxLayout()
        main.setSpacing(15)
        outer.addLayout(main, 1)
        self.heading = label("محتوای دلخواهت را به یادگیری تبدیل کن", "title")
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
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        status_layout.addWidget(self.progress)
        main.addWidget(status)
        self.nav.idClicked.connect(self.show_page)
        self.show_page(0)
        self.refresh()
        self.dashboard_timer = QTimer(self)
        self.dashboard_timer.setInterval(60000)
        self.dashboard_timer.timeout.connect(self.refresh)
        self.dashboard_timer.start()

    def first_run(self):
        if not self.interactive or self.store.get_setting("onboarding_done", False):
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("به VocabCast خوش آمدی")
        dialog.resize(560, 400)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("شروع یادگیری از فایل‌های خودت", "title"))
        layout.addWidget(
            label(
                "برای متن و زیرنویس می‌توانی همین الان شروع کنی. برای صدا و ترجمه، مدل‌های رایگان را از تنظیمات دریافت کن؛ ابزار جداگانه نصب نمی‌شود."
            )
        )
        sizes = [self.pipeline.models.size(k) / 1024**2 for k in self.model_labels]
        layout.addWidget(
            label(
                f"حجم مدل‌ها در مجموع {sum(sizes):.0f} MiB است و روی دیسک می‌مانند. فضای موردنیاز و پیشرفت پیش از دانلود نمایش داده می‌شود. رسانهٔ شخصی روی دستگاه پردازش می‌شود."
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
        notice = label(
            "یک‌بار مدل‌های رایگان را با اجازهٔ خودت دریافت کن؛ پس از آن پردازش فایل و یادگیری آفلاین است. فایل اصلی تو نگه داشته یا آپلود نمی‌شود.",
            "notice",
        )
        layout.addWidget(notice)
        options = QGroupBox("تنظیمات مشترک منبع")
        form = QFormLayout(options)
        self.source_title = QLineEdit()
        self.source_title.setPlaceholderText("اختیاری؛ عنوان فایل یا لینک به‌صورت خودکار استفاده می‌شود")
        form.addRow("نام مجموعه", self.source_title)
        filter_row = QHBoxLayout()
        self.minimum = QComboBox()
        self.minimum.addItems(["A1", "A2", "B1", "B2", "C1", "C2"])
        self.minimum.setCurrentText(self.store.get_setting("minimum", "B1"))
        self.minimum.setLayoutDirection(Qt.LeftToRight)
        self.include_unknown = QCheckBox("واژه‌های طبقه‌بندی‌نشده هم نمایش داده شوند")
        self.include_unknown.setChecked(self.store.get_setting("include_unknown", True))
        filter_row.addWidget(self.minimum)
        filter_row.addWidget(self.include_unknown)
        form.addRow("حداقل سطح CEFR", filter_row)
        form.addRow("", label("مثلاً B1 شامل B1، B2، C1 و C2 است. سطح‌ها تخمینی‌اند.", "subtitle"))
        sub_row = QHBoxLayout()
        self.subtitle_path = QLineEdit()
        self.subtitle_path.setReadOnly(True)
        self.subtitle_path.setPlaceholderText("اختیاری: متن یا زیرنویس انگلیسیِ همین فایل")
        sub_row.addWidget(self.subtitle_path, 1)
        sub_row.addWidget(button("انتخاب", self.pick_subtitle))
        sub_row.addWidget(button("پاک کردن", self.subtitle_path.clear))
        form.addRow("متن همراه فایل", sub_row)
        grid = QGridLayout()
        grid.setSpacing(14)
        online = QGroupBox("۰۱  افزودن لینک")
        online_layout = QVBoxLayout(online)
        online_layout.addWidget(
            label("زیرنویس عمومی YouTube، فید RSS یا لینک مستقیم صدا و ویدیو", "subtitle")
        )
        self.url = QLineEdit()
        self.url.setLayoutDirection(Qt.LeftToRight)
        self.url.setPlaceholderText("https://…")
        online_layout.addWidget(self.url)
        self.rights = QCheckBox("اجازهٔ استفاده و دریافت این محتوای عمومی را دارم")
        self.rights.setChecked(False)
        online_layout.addWidget(self.rights)
        online_layout.addWidget(button("آماده‌سازی لینک", self.import_url, True))
        grid.addWidget(online, 0, 0, 1, 2)
        video = DropBox("۰۲  آپلود ویدیو", {".mp4", ".mkv", ".mov", ".webm"})
        vl = QVBoxLayout(video)
        vl.addWidget(label("MP4 · MKV\nفایل را اینجا رها کن یا انتخاب کن.", "subtitle"))
        vl.addWidget(button("انتخاب ویدیو", lambda: self.pick_media("video")))
        video.dropped.connect(self.import_file)
        grid.addWidget(video, 1, 0)
        audio = DropBox("۰۳  آپلود صدا", {".mp3", ".wav", ".m4a", ".flac", ".ogg"})
        al = QVBoxLayout(audio)
        al.addWidget(label("MP3 · WAV\nتبدیل گفتار روی همین دستگاه انجام می‌شود.", "subtitle"))
        al.addWidget(button("انتخاب صدا", lambda: self.pick_media("audio")))
        audio.dropped.connect(self.import_file)
        grid.addWidget(audio, 1, 1)
        layout.addLayout(grid)
        layout.addWidget(options)
        extras = QHBoxLayout()
        extras.addWidget(button("ورود متن یا زیرنویس", self.pick_transcript))
        extras.addWidget(button("آزمایش با متن نمونه", self.import_demo))
        extras.addWidget(button("مدل‌ها و راه‌اندازی", lambda: self.show_page(4)))
        layout.addLayout(extras)
        pending = QGroupBox("پردازش‌های قابل ادامه")
        pending_layout = QVBoxLayout(pending)
        self.pending = QComboBox()
        pending_layout.addWidget(self.pending)
        pending_row = QHBoxLayout()
        pending_row.addWidget(button("ادامه / بازکردن پیش‌نمایش", self.resume_job))
        pending_row.addWidget(button("حذف پردازش انتخابی", self.discard_job))
        pending_layout.addLayout(pending_row)
        layout.addWidget(pending)
        layout.addStretch()

    def build_preview(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.stack.addWidget(page)
        layout.addWidget(
            label(
                "همهٔ نامزدهای این سطح نمایش داده می‌شوند. تیک‌ها را تغییر بده؛ با دوبار کلیک معنی را بازبینی کن. تا تأیید تو هیچ مجموعه‌ای ساخته نمی‌شود.",
                "notice",
            )
        )
        self.preview_title = QLineEdit()
        self.preview_title.editingFinished.connect(self.persist_preview_title)
        layout.addWidget(self.preview_title)
        filters = QHBoxLayout()
        self.preview_search = QLineEdit()
        self.preview_search.setPlaceholderText("جست‌وجو در واژه‌ها و تعریف‌ها…")
        filters.addWidget(self.preview_search, 1)
        self.preview_minimum = QComboBox()
        self.preview_minimum.addItems(["A1", "A2", "B1", "B2", "C1", "C2"])
        filters.addWidget(self.preview_minimum)
        self.preview_unknown = QCheckBox("Unknown")
        filters.addWidget(self.preview_unknown)
        filters.addWidget(button("اعمال سطح", self.refilter))
        layout.addLayout(filters)
        self.preview_count = label("هنوز منبعی پردازش نشده.", "subtitle")
        layout.addWidget(self.preview_count)
        self.candidate_model = CandidateModel()
        self.proxy = CandidateProxy()
        self.proxy.setSourceModel(self.candidate_model)
        self.preview_table = QTableView()
        self.preview_table.setModel(self.proxy)
        self.preview_table.setSortingEnabled(True)
        self.preview_table.setAlternatingRowColors(True)
        self.preview_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.preview_table.verticalHeader().hide()
        self.preview_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.preview_table.setColumnWidth(0, 62)
        self.preview_table.setColumnWidth(1, 180)
        self.preview_table.setColumnWidth(2, 85)
        self.preview_table.setColumnWidth(4, 65)
        self.preview_table.setColumnWidth(5, 110)
        self.preview_table.setLayoutDirection(Qt.LeftToRight)
        self.preview_table.doubleClicked.connect(self.edit_candidate)
        layout.addWidget(self.preview_table, 1)
        actions = QHBoxLayout()
        actions.addWidget(button("انتخاب نتایج جست‌وجو", lambda: self.select_visible(True)))
        actions.addWidget(button("لغو انتخاب نتایج", lambda: self.select_visible(False)))
        actions.addStretch()
        self.generate_button = button("تولید فلش‌کارت — تأیید انتخاب‌ها", self.confirm_generate, True)
        self.generate_button.setToolTip("Generate Flashcards")
        self.generate_button.setEnabled(False)
        actions.addWidget(self.generate_button)
        layout.addLayout(actions)
        self.preview_search.textChanged.connect(self.proxy.setFilterFixedString)
        self.candidate_model.dataChanged.connect(self.preview_changed)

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
        top.addWidget(button("خروجی Anki", self.export))
        layout.addLayout(top)
        self.category_combo = QComboBox()
        self.category_combo.addItem("همهٔ دسته‌ها", None)
        self.category_combo.currentIndexChanged.connect(self.filter_library)
        layout.addWidget(self.category_combo)
        self.library_search = QLineEdit()
        self.library_search.setPlaceholderText("جست‌وجو در واژه‌ها، معنی فارسی و متن منبع…")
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
        layout.addWidget(self.library_table, 1)
        actions = QHBoxLayout()
        actions.addWidget(button("نمایش کارت", self.view_card))
        actions.addWidget(button("ویرایش معنی‌ها", self.edit_card))
        actions.addWidget(button("بلدم / بازگشت به یادگیری", self.toggle_known))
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
        self.review_front.setObjectName("card")
        front_layout = QVBoxLayout(self.review_front)
        front_layout.addStretch()
        self.review_word = label("آمادهٔ مرور؟", "hero")
        self.review_word.setAlignment(Qt.AlignCenter)
        self.review_word.setLayoutDirection(Qt.LeftToRight)
        front_layout.addWidget(self.review_word)
        self.review_ipa = label("", "subtitle")
        self.review_ipa.setAlignment(Qt.AlignCenter)
        self.review_ipa.setLayoutDirection(Qt.LeftToRight)
        front_layout.addWidget(self.review_ipa)
        front_layout.addWidget(button("شنیدن تلفظ آمریکایی", self.speak))
        front_layout.addStretch()
        layout.addWidget(self.review_front, 1)
        self.review_back = QTextBrowser()
        self.review_back.setOpenExternalLinks(False)
        self.review_back.hide()
        layout.addWidget(self.review_back, 2)
        self.reveal_button = button("نمایش پاسخ", self.reveal, True)
        layout.addWidget(self.reveal_button)
        row = QHBoxLayout()
        self.rating_buttons = []
        for rating, title in [
            (1, "دوباره · Again"),
            (2, "سخت · Hard"),
            (3, "خوب · Good"),
            (4, "آسان · Easy"),
        ]:
            control = button(title, lambda checked=False, r=rating: self.rate(r))
            control.setEnabled(False)
            row.addWidget(control)
            self.rating_buttons.append(control)
        row.addWidget(button("این واژه را بلدم", self.review_known))
        layout.addLayout(row)

    def build_settings(self):
        body, layout = self.scroll_page()
        layout.addWidget(
            label(
                "مدل‌ها فقط یک‌بار و پس از تأیید تو دانلود می‌شوند. رسانهٔ شخصی برای هیچ سرویس ترجمه یا هوش مصنوعی فرستاده نمی‌شود.",
                "notice",
            )
        )
        models = QGroupBox("مدل‌های رایگان محلی")
        ml = QVBoxLayout(models)
        self.model_labels = {}
        for key, title in [
            ("whisper-tiny", "تبدیل گفتار انگلیسی به متن — Whisper tiny"),
            ("translate-en-fa", "ترجمهٔ انگلیسی به فارسی — M2M100 418M int8"),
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
        device = QGroupBox("دستگاه و حریم خصوصی")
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
        backup = QGroupBox("مرور و پشتیبان")
        bl = QVBoxLayout(backup)
        row = QHBoxLayout()
        row.addWidget(label(f"FSRS {FSRS_VERSION} · نگه‌داری هدف"))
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
        self.nav_buttons[index].setChecked(True)
        self.heading.setText(
            [
                "محتوای دلخواهت را به یادگیری تبدیل کن",
                "پیش از ساخت، انتخاب کن",
                "واژگان تو، از همهٔ منبع‌ها",
                "یک قدم کوچک برای یادگیری ماندگار",
                "همه‌چیز زیر کنترل تو",
            ][index]
        )
        if index == 2:
            self.refresh_library()
        if index == 3:
            self.load_review()
        if index == 4:
            self.refresh_settings()

    def error(self, message):
        self.status_label.setText(message)
        if self.interactive:
            QMessageBox.warning(self, "VocabCast", message)

    def available(self):
        if self.task and self.task.isRunning():
            self.error("یک پردازش در حال اجراست؛ صبر کن یا توقف امن را بزن.")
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
        self.import_body.setEnabled(False)
        self.generate_button.setEnabled(False)
        self.stack.widget(1).setEnabled(False)
        self.task.start()

    def on_progress(self, message, fraction):
        self.status_label.setText(message)
        if fraction < 0:
            self.progress.setRange(0, 0)
        else:
            self.progress.setRange(0, 1000)
            self.progress.setValue(int(max(0, min(1, fraction)) * 1000))

    def on_failure(self, message):
        self.status_label.setText(message)
        if self.interactive and not self.closing_after_cancel:
            QMessageBox.warning(self, "پردازش متوقف شد", message)

    def on_task_finished(self):
        self.cancel_button.hide()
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
            self.status_label.setText("در حال توقف امن؛ پردازش جاریِ مدل باید پایان یابد…")
            self.cancel_button.setEnabled(False)

    def on_result(self, result):
        result = result or {}
        kind = result.get("kind")
        if kind == "preview":
            self.load_preview(result["job_id"])
        elif kind == "draft_review":
            self.status_label.setText("کارت‌ها آماده‌اند؛ معنی‌ها و ترجمه‌ها را پیش از ذخیره بازبینی کن.")
            QTimer.singleShot(0, lambda: self.review_drafts(result["job_id"]))
        elif kind == "completed":
            self.status_label.setText("مجموعه ساخته و ذخیره شد؛ آمادهٔ مرور است.")
            self.jid = None
            self.candidate_model.reset_rows([])
            self.show_page(2)
        elif kind == "episodes":
            episodes = result["episodes"]
            names = [f"{i + 1}. {e['title']}" for i, e in enumerate(episodes)]
            selected, ok = QInputDialog.getItem(self, "انتخاب قسمت", "کدام قسمت را می‌خواهی؟", names, 0, False)
            if ok:
                self.pipeline.select_episode(result["job_id"], episodes[names.index(selected)])
                QTimer.singleShot(0, lambda: self.start_prepare(result["job_id"]))
        elif kind == "model":
            self.status_label.setText("مدل آماده است؛ می‌توانی ورودی را پردازش کنی.")
        self.progress.setRange(0, 1000)
        self.progress.setValue(1000)

    def create_job(self, spec, default_title):
        if not self.available():
            return
        custom = self.source_title.text().strip()
        spec["custom_title"] = bool(custom)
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
            self.error("برای دریافت آنلاین، اجازهٔ استفاده از محتوا را تأیید کن.")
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
        path, _ = QFileDialog.getOpenFileName(self, "انتخاب فایل", "", filt)
        if path:
            self.import_file(path)

    def import_file(self, path):
        spec = {"kind": "file", "path": str(Path(path).resolve())}
        if self.subtitle_path.text():
            spec["transcript"] = self.subtitle_path.text()
        self.create_job(spec, Path(path).stem)

    def pick_subtitle(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "متن انگلیسی همان رسانه", "", "Transcript (*.srt *.vtt *.txt)"
        )
        if path:
            self.subtitle_path.setText(path)

    def pick_transcript(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "انتخاب متن انگلیسی", "", "Transcript (*.srt *.vtt *.txt)"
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
        self.preview_minimum.setCurrentText(job["minimum"])
        self.preview_unknown.setChecked(bool(job["include_unknown"]))
        self.candidate_model.reset_rows(self.store.candidates(jid))
        self.preview_changed()
        self.show_page(1)
        self.status_label.setText("پیش‌نمایش کامل شد. انتخاب‌ها را بازبینی و ساخت کارت را تأیید کن.")

    def persist_preview_title(self):
        if self.jid and self.preview_title.text().strip() and self.candidate_model.rows:
            if not self.task or not self.task.isRunning():
                self.store.update_job(self.jid, title=self.preview_title.text().strip())

    def preview_changed(self, *args):
        rows = self.candidate_model.rows
        self.preview_count.setText(
            f"حداقل {self.preview_minimum.currentText()} · {len(rows):,} نامزد متمایز · {sum(c.selected for c in rows):,} انتخاب‌شده · {sum(c.ambiguous for c in rows):,} معنی مبهم"
        )
        self.generate_button.setEnabled(self.preview_ready() and not (self.task and self.task.isRunning()))
        if self.jid and (not self.task or not self.task.isRunning()):
            self.store.save_candidates(self.jid, rows)

    def preview_ready(self):
        if not self.jid or not any(c.selected for c in self.candidate_model.rows):
            return False
        job = self.store.job(self.jid)
        return job["stage"] == "preview" and job["state"] == "awaiting_confirmation"

    def select_visible(self, selected):
        for i in range(self.proxy.rowCount()):
            source = self.proxy.mapToSource(self.proxy.index(i, 0))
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
        if not self.jid or not self.available():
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
                self.status_label.setText("پیش‌نویس کارت‌ها محفوظ است؛ از پردازش‌های ناتمام ادامه بده.")
                self.refresh()
        except UserError as exc:
            self.error(str(exc))

    def refresh(self):
        stats = self.store.stats()
        self.stats_label.setText(
            f"{stats['total']:,} واژهٔ یکتا  ·  {stats['due']:,} کارت آمادهٔ مرور  ·  {stats['known']:,} واژهٔ آشنا"
        )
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
            self.pending.addItem(f"{job['title']} — {states.get(job['state'], 'پردازش ناتمام')}", job["id"])
        if self.stack.currentIndex() == 2:
            self.refresh_library()
        if self.stack.currentIndex() == 4:
            self.refresh_settings()

    def refresh_library(self):
        category = self.category_combo.currentData()
        self.category_combo.blockSignals(True)
        self.category_combo.clear()
        self.category_combo.addItem("همهٔ دسته‌ها", None)
        for c in self.store.categories():
            self.category_combo.addItem(c["name"], c["id"])
        self.category_combo.setCurrentIndex(max(0, self.category_combo.findData(category)))
        self.category_combo.blockSignals(False)
        current = self.deck_combo.currentData()
        self.deck_combo.blockSignals(True)
        self.deck_combo.clear()
        self.deck_combo.addItem("همهٔ مجموعه‌ها", None)
        for deck in self.store.decks():
            category = f" · {deck['category']}" if deck.get("category") else ""
            self.deck_combo.addItem(f"{deck['title']}  ({deck['count']}){category}", deck["id"])
        index = self.deck_combo.findData(current)
        self.deck_combo.setCurrentIndex(max(0, index))
        self.deck_combo.blockSignals(False)
        self.filter_library()

    def filter_library(self, *args):
        rows = self.store.library(
            self.library_search.text().strip(),
            self.deck_combo.currentData(),
            category_id=self.category_combo.currentData(),
        )
        self.library_model.reset_rows(rows)
        self.library_count.setText(f"{len(rows):,} واژهٔ یکتا")

    def selected_library_row(self):
        index = self.library_table.currentIndex()
        if not index.isValid():
            self.error("ابتدا یک واژه را از جدول انتخاب کن.")
            return None
        return self.library_model.rows[index.row()]

    def view_card(self, *args):
        row = self.selected_library_row()
        if not row:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(row["item"])
        dialog.resize(760, 780)
        layout = QVBoxLayout(dialog)
        browser = QTextBrowser()
        browser.setHtml(card_html(row["content"]))
        layout.addWidget(browser)
        sources = self.store.sources(row["id"])
        layout.addWidget(
            label("منبع‌ها: " + " · ".join(f"{s['title']} ({s['frequency']})" for s in sources), "subtitle")
        )
        layout.addWidget(button("بستن", dialog.accept))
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
        did = self.deck_combo.currentData()
        if not did:
            self.error("از فهرست بالا یک مجموعهٔ مشخص را انتخاب کن.")
            return
        deck = next(d for d in self.store.decks() if d["id"] == did)
        dialog = QDialog(self)
        dialog.setWindowTitle("نام و دستهٔ مجموعه")
        dialog.setMinimumWidth(450)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        layout.addLayout(form)
        title = QLineEdit(deck["title"])
        category = QComboBox()
        category.addItem("بدون دسته", None)
        for c in self.store.categories():
            category.addItem(c["name"], c["id"])
        category.setCurrentIndex(max(0, category.findData(deck["category_id"])))
        form.addRow("نام مجموعه", title)
        form.addRow("دسته", category)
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
        name, ok = QInputDialog.getText(self, "دستهٔ جدید", "نام دسته:")
        if ok:
            try:
                self.store.add_category(name)
                self.refresh_library()
            except UserError as exc:
                self.error(str(exc))

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, "خروجی Anki", "VocabCast.tsv", "Anki TSV (*.tsv)")
        if path:
            try:
                count = export_anki(self.store, Path(path), self.deck_combo.currentData())
                self.status_label.setText(
                    f"{count} واژه با کدگذاری UTF-8 صادر شد. در Anki ستون‌های Front و Back را نگاشت کن."
                )
            except OSError:
                self.error("ذخیرهٔ خروجی ممکن نشد. مسیر و فضای دیسک را بررسی کن.")

    def load_review(self):
        rows = self.store.library(due_only=True)
        self.current_card = rows[0] if rows else None
        self.review_back.hide()
        self.review_front.show()
        self.reveal_button.setEnabled(bool(rows))
        for b in self.rating_buttons:
            b.setEnabled(False)
        daily = self.store.review_dashboard()
        self.review_status.setText(
            f"{len(rows)} آمادهٔ مرور · {daily['reviews_today']} مرور امروز · "
            f"{daily['words_today']} واژهٔ مرورشده · {daily['new']} جدید\n"
            f"زمان دستگاه: {datetime.now().astimezone().strftime('%Y-%m-%d %H:%M %Z')}"
        )
        if self.current_card:
            content = self.current_card["content"]
            self.review_word.setText(content["item"])
            self.review_ipa.setText(content.get("ipa") or "تلفظ نوشتاری در دسترس نیست")
        else:
            self.review_word.setText("مرور فعلی تمام شد")
            self.review_ipa.setText("وقتی کارت دیگری سررسید شود، اینجا می‌بینی.")

    def reveal(self):
        if not self.current_card:
            return
        self.review_front.hide()
        self.review_back.setHtml(card_html(self.current_card["content"]))
        self.review_back.show()
        for b in self.rating_buttons:
            b.setEnabled(True)
        self.reveal_button.setEnabled(False)

    def rate(self, rating):
        if not self.current_card:
            return
        card = self.current_card
        for b in self.rating_buttons:
            b.setEnabled(False)
        try:
            updated = self.store.rate(card["id"], rating, card["version"])
            local = updated.due.astimezone().strftime("%Y-%m-%d %H:%M")
            self.status_label.setText(f"مرور ذخیره شد؛ نوبت بعدی این کارت: {local}")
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
                        "صدای انگلیسی آمریکایی روی این دستگاه در دسترس نیست. تلفظ نوشتاری را ببین یا از صدای زبان ویندوز استفاده کن."
                    )
                    return
                self.tts.setVoice(voices[0])
            self.tts.say(self.current_card["content"]["item"])
        except Exception:
            self.error("پخش تلفظ روی این دستگاه در دسترس نیست.")

    def refresh_settings(self):
        for key, control in self.model_labels.items():
            size = self.pipeline.models.size(key) / 1024**2
            title = "Whisper tiny · گفتار" if key == "whisper-tiny" else "M2M100 · فارسی"
            ready = "آماده" if self.pipeline.models.ready(key) else "دریافت نشده / ناقص"
            control.setText(f"{title} — {size:.1f} MiB — {ready}")
        info = hardware(self.pipeline.paths.root)
        self.hardware_label.setText(
            f"CPU: {info['cpu']} · {info['cores']} هسته\n"
            f"RAM: {info['ram_available'] / 1024**3:.1f} GiB آزاد از {info['ram_total'] / 1024**3:.1f} GiB\n"
            f"فضای آزاد: {info['disk_free'] / 1024**3:.1f} GiB · پردازش: CPU int8\n{info['gpu']}"
            + (
                "\nRAM آزاد کم است؛ یک پردازش با یک رشته اجرا می‌شود. فایل کوتاه یا متن را امتحان کن."
                if info["memory_warning"]
                else ""
            )
        )

    def download_model(self, key):
        if not self.available():
            return
        size = self.pipeline.models.size(key) / 1024**2
        answer = QMessageBox.question(
            self,
            "اجازهٔ دانلود مدل رایگان",
            f"مدل {key} حدود {size:.1f} MiB دانلود و همین مقدار فضا مصرف می‌کند.\n"
            "حداقل ۱۰۰ MiB فضای اضافه برای حاشیهٔ اطمینان لازم است.\n"
            "دانلود از Hugging Face انجام می‌شود؛ متن و رسانهٔ تو فرستاده نمی‌شود.\n"
            "در صورت قطع ارتباط امکان ادامه وجود دارد. دانلود شروع شود؟",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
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
        self.status_label.setText("تنظیم مرور ذخیره شد؛ در زمان‌بندی مرورهای بعدی اعمال می‌شود.")

    def backup(self):
        if not self.available():
            return
        name = "VocabCast-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".sqlite3"
        path, _ = QFileDialog.getSaveFileName(self, "ذخیرهٔ پشتیبان", name, "SQLite backup (*.sqlite3)")
        if path:
            try:
                self.store.backup(Path(path))
                self.status_label.setText("پشتیبان شامل کارت‌ها، دسته‌ها، تنظیمات و تاریخچهٔ مرور ذخیره شد.")
            except (OSError, UserError) as exc:
                self.error(str(exc))

    def restore(self):
        if not self.available():
            return
        path, _ = QFileDialog.getOpenFileName(self, "انتخاب پشتیبان", "", "SQLite backup (*.sqlite3)")
        if not path:
            return
        answer = QMessageBox.question(
            self,
            "بازیابی پشتیبان",
            "اطلاعات فعلی با پشتیبان جایگزین می‌شود. قبل از آن یک نسخهٔ ایمنی ذخیره می‌شود. ادامه می‌دهی؟",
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
            self.status_label.setText("پشتیبان بازیابی شد؛ پیشرفت مرور هم برگشت.")
        except (OSError, UserError) as exc:
            self.error(str(exc))

    def show_help(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("راهنمای VocabCast")
        dialog.resize(800, 720)
        layout = QVBoxLayout(dialog)
        browser = QTextBrowser()
        browser.setOpenExternalLinks(False)
        browser.setMarkdown((ASSETS / "help-fa.md").read_text(encoding="utf8"))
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
