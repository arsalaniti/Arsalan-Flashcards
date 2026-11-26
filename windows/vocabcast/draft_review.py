"""Editable, resumable translation review before GUI-generated cards enter the learning library."""

from PySide6.QtCore import QSortFilterProxyModel, QStringListModel, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QMessageBox,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
)

from .localization import tr
from .dialogs import CardEditor
from .domain import UserError
from .exporting import card_html


class DraftReviewDialog(QDialog):
    def __init__(self, pipeline, jid, parent=None):
        super().__init__(parent)
        self.pipeline, self.jid = pipeline, jid
        self.setWindowTitle(tr("بازبینی معنی‌ها و ترجمه‌ها پیش از ذخیره"))
        self.resize(1000, 760)
        self.setMinimumSize(760, 560)
        self.setLayoutDirection(Qt.RightToLeft)
        layout = QVBoxLayout(self)
        notice = QLabel(
            tr("کارت‌ها هنوز وارد مجموعه و صف مرور نشده‌اند. ترجمهٔ ماشینی ممکن است معنی جمله را اشتباه منتقل کند. "
            "واژه‌ها را انتخاب کن، جملهٔ انگلیسی و ترجمه را بخوان و موارد نادرست را اصلاح کن.")
        )
        notice.setWordWrap(True)
        notice.setObjectName("notice")
        layout.addWidget(notice)
        body = QHBoxLayout()
        left = QVBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("جست‌وجوی واژه…"))
        left.addWidget(self.search)
        self.model = QStringListModel(self)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.search.textChanged.connect(self.proxy.setFilterFixedString)
        self.list = QListView()
        self.list.setModel(self.proxy)
        self.list.setLayoutDirection(Qt.LeftToRight)
        self.list.selectionModel().currentChanged.connect(self.show_card)
        left.addWidget(self.list, 1)
        self.edit_button = QPushButton("اصلاح معنی و ترجمهٔ این کارت")
        self.edit_button.clicked.connect(self.edit_card)
        left.addWidget(self.edit_button)
        body.addLayout(left, 1)
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(False)
        body.addWidget(self.browser, 3)
        layout.addLayout(body, 1)
        self.acknowledge = QCheckBox(tr("معنی‌ها و ترجمه‌ها را بازبینی کردم؛ کارت‌ها ذخیره شوند."))
        self.acknowledge.setObjectName("draft_review_acknowledgement")
        layout.addWidget(self.acknowledge)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.save_button = buttons.button(QDialogButtonBox.Save)
        self.save_button.setText(tr("ذخیرهٔ مجموعهٔ بازبینی‌شده"))
        self.save_button.setObjectName("save_reviewed_deck")
        self.save_button.setEnabled(False)
        buttons.button(QDialogButtonBox.Cancel).setText(tr("بعداً ادامه می‌دهم"))
        self.acknowledge.toggled.connect(self.save_button.setEnabled)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.reload()

    def reload(self, key=None):
        self.rows = [c for c in self.pipeline.store.candidates(self.jid) if c.selected]
        self.drafts = self.pipeline.store.drafts(self.jid)
        if not self.rows or any(c.key not in self.drafts for c in self.rows):
            raise UserError("آماده‌سازی بعضی کارت‌ها کامل نیست؛ دوباره آماده‌سازی کن.")
        self.model.setStringList([c.item for c in self.rows])
        row = next((i for i, c in enumerate(self.rows) if c.key == key), 0)
        self.list.setCurrentIndex(self.proxy.mapFromSource(self.model.index(row)))
        self.show_card()

    def current(self):
        index = self.proxy.mapToSource(self.list.currentIndex())
        return self.rows[index.row()] if index.isValid() else None

    def show_card(self, *args):
        candidate = self.current()
        self.edit_button.setEnabled(candidate is not None)
        self.browser.setHtml(card_html(self.drafts[candidate.key].to_dict()) if candidate else "")

    def edit_card(self):
        candidate = self.current()
        if candidate is None:
            return
        dialog = CardEditor(self.drafts[candidate.key].to_dict(), self)
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            key = self.pipeline.edit_draft(self.jid, candidate.key, dialog.values())
        except UserError as exc:
            QMessageBox.warning(self, tr("اطلاعات کارت کامل نیست"), str(exc))
            return
        self.acknowledge.setChecked(False)
        self.reload(key)

    def accept(self):
        if self.acknowledge.isChecked():
            super().accept()
