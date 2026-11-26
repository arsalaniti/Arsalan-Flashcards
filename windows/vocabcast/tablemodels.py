from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QSortFilterProxyModel
from PySide6.QtGui import QColor

from .domain import LEVELS
from .localization import tr


class CandidateModel(QAbstractTableModel):
    HEADERS = ["انتخاب", "واژه / عبارت", "CEFR ≈", "معنی در بافت", "تکرار", "جملهٔ منبع"]

    def __init__(self, rows=None, parent=None):
        super().__init__(parent)
        self.rows = rows or []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.HEADERS)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        candidate = self.rows[index.row()]
        column = index.column()
        if role == Qt.ItemDataRole.CheckStateRole and column == 0:
            return Qt.CheckState.Checked if candidate.selected else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.DisplayRole:
            return [
                "",
                "\u200e" + candidate.item + "\u200e",
                candidate.level or "Unknown",
                candidate.extra.get("preview_persian") or (
                    tr("نیاز به بررسی یا ترجمه") if candidate.extra.get("batch_preview")
                    else candidate.definition or tr("نیازمند تعریف دستی")
                ),
                candidate.frequency,
                "\u200e" + candidate.sentence + "\u200e",
            ][column]
        if role == Qt.ItemDataRole.UserRole:
            return (
                LEVELS.index(candidate.level)
                if column == 2 and candidate.level in LEVELS
                else (6 if column == 2 else self.data(index, Qt.ItemDataRole.DisplayRole))
            )
        if role == Qt.ItemDataRole.ToolTipRole:
            return candidate.sentence + "\n" + candidate.classification + "\n" + "\n".join(candidate.warnings)
        if role == Qt.ItemDataRole.ForegroundRole and column == 2:
            return QColor("#D1AEFF" if candidate.level else "#E7BD8D")
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if column in (0, 2, 4):
                return Qt.AlignmentFlag.AlignCenter
            if column in (1, 5):
                return Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
            return Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight
        return None

    def flags(self, index):
        flags = super().flags(index)
        if index.column() == 0:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if index.isValid() and index.column() == 0 and role == Qt.ItemDataRole.CheckStateRole:
            self.rows[index.row()].selected = (
                value == Qt.CheckState.Checked.value or value == Qt.CheckState.Checked
            )
            self.dataChanged.emit(index, index, [role])
            return True
        return False

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return tr(self.HEADERS[section])
        return None

    def reset_rows(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


class CandidateProxy(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.setFilterKeyColumn(-1)
        self.setSortRole(Qt.ItemDataRole.UserRole)


class LibraryModel(QAbstractTableModel):
    HEADERS = ["واژه", "معنی فارسی", "سطح ≈", "مجموعه", "وضعیت"]

    def __init__(self, rows=None, parent=None):
        super().__init__(parent)
        self.rows = rows or []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.HEADERS)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        card = row["content"]
        if role == Qt.ItemDataRole.DisplayRole:
            return [
                card["item"],
                card["persian"] or tr("نیاز به تکمیل معنی"),
                card.get("level") or "Unknown",
                row["title"],
                tr("بلدم" if row["known"] else (
                    "نیاز به تکمیل معنی" if card.get("answer_status") == "pending" else
                    "در حال یادگیری"
                )),
            ][index.column()]
        if role == Qt.ItemDataRole.ToolTipRole:
            return card["source_sentence"]
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return tr(self.HEADERS[section])
        return None

    def reset_rows(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


class DeckModel(LibraryModel):
    HEADERS = ["نام بسته", "دسته", "تعداد کارت‌ها", "نیاز به تکمیل معنی"]

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return [row["title"], row["category"] or tr("بدون دسته"),
                    row["count"], row["pending"]][index.column()]
        if role == Qt.ItemDataRole.TextAlignmentRole and index.column() >= 2:
            return Qt.AlignmentFlag.AlignCenter
        return None
