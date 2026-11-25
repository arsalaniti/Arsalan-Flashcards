from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QSortFilterProxyModel
from PySide6.QtGui import QColor

from .domain import LEVELS


class CandidateModel(QAbstractTableModel):
    HEADERS = ["انتخاب", "واژه / عبارت", "CEFR ≈", "تعریف پیشنهادی در بافت", "تکرار", "بازبینی"]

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
                candidate.item,
                candidate.level or "Unknown",
                candidate.definition or "نیازمند تعریف دستی",
                candidate.frequency,
                "نیاز به بازبینی" if candidate.ambiguous or candidate.warnings else "لغت‌نامه",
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
            return QColor("#6861c3" if candidate.level else "#a16c26")
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return Qt.AlignmentFlag.AlignCenter if column in (0, 2, 4) else Qt.AlignmentFlag.AlignVCenter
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
            return self.HEADERS[section]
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
                card["persian"],
                card.get("level") or "Unknown",
                row["title"],
                "بلدم" if row["known"] else "در حال یادگیری",
            ][index.column()]
        if role == Qt.ItemDataRole.ToolTipRole:
            return card["source_sentence"]
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.HEADERS[section]
        return None

    def reset_rows(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()
