"""Table of spoken lines with editable Vietnamese text."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import (
    QAbstractItemModel,
    QEvent,
    QModelIndex,
    QObject,
    QRect,
    QSize,
    Qt,
    QTimer,
    pyqtSignal,
)
from PyQt6.QtGui import QBrush, QColor, QKeyEvent, QPainter
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QPlainTextEdit,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from video_downloader.desktop.player import format_time
from video_downloader.desktop.theme import TOKENS

TIME, ORIGINAL, VIETNAMESE = range(3)
PADDING = (10, 9, -10, -9)
TEXT_FLAGS = int(
    Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft
)


class RowDelegate(QStyledItemDelegate):
    """Pad the text, separate rows with a line, and highlight the row being spoken."""

    def paint(
        self, painter: QPainter | None, option: QStyleOptionViewItem, index: QModelIndex
    ) -> None:
        if painter is None:
            return
        table = self.parent()
        playing = isinstance(table, ScriptTable) and index.row() == table.playing_row
        painter.save()
        if playing:
            painter.fillRect(option.rect, QColor(TOKENS["fill_selected"]))
            if index.column() == TIME:
                bar = QRect(option.rect)
                bar.setWidth(3)
                painter.fillRect(bar, QColor(TOKENS["accent_line"]))
        painter.setPen(QColor(TOKENS["divider"]))
        painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
        color = index.data(Qt.ItemDataRole.ForegroundRole)
        plain = QColor(TOKENS["text_primary"])
        painter.setPen(color.color() if isinstance(color, QBrush) else plain)
        painter.setFont(option.font)
        painter.drawText(option.rect.adjusted(*PADDING), TEXT_FLAGS, str(index.data() or ""))
        painter.restore()

    def sizeHint(  # noqa: N802
        self, option: QStyleOptionViewItem, index: QModelIndex
    ) -> QSize:
        table = self.parent()
        text = str(index.data() or "")
        if index.column() == TIME or not isinstance(table, ScriptTable):
            size = option.fontMetrics.size(0, text)
        else:
            width = table.columnWidth(index.column()) - PADDING[0] + PADDING[2]
            size = option.fontMetrics.boundingRect(0, 0, width, 10000, TEXT_FLAGS, text).size()
        return size + QSize(PADDING[0] - PADDING[2], PADDING[1] - PADDING[3])


class LineEditorDelegate(RowDelegate):
    """Edit a wrapped line in place; Enter saves it and Escape leaves it unchanged."""

    def createEditor(  # noqa: N802
        self, parent: QWidget | None, _option: QStyleOptionViewItem, _index: QModelIndex
    ) -> QWidget:
        editor = QPlainTextEdit(parent)
        editor.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        editor.setTabChangesFocus(True)
        return editor

    def setEditorData(self, editor: QWidget | None, index: QModelIndex) -> None:  # noqa: N802
        assert isinstance(editor, QPlainTextEdit)
        editor.setPlainText(str(index.data(Qt.ItemDataRole.EditRole) or ""))
        editor.selectAll()

    def setModelData(  # noqa: N802
        self, editor: QWidget | None, model: QAbstractItemModel | None, index: QModelIndex
    ) -> None:
        assert isinstance(editor, QPlainTextEdit) and model is not None
        model.setData(index, " ".join(editor.toPlainText().split()), Qt.ItemDataRole.EditRole)

    def updateEditorGeometry(  # noqa: N802
        self, editor: QWidget | None, option: QStyleOptionViewItem, _index: QModelIndex
    ) -> None:
        if editor:
            # Leave room for one more wrapped line while typing.
            editor.setGeometry(option.rect.adjusted(0, 0, 0, 22))

    def eventFilter(self, editor: QObject | None, event: QEvent | None) -> bool:  # noqa: N802
        if (
            isinstance(event, QKeyEvent)
            and event.type() == QEvent.Type.KeyPress
            and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and isinstance(editor, QPlainTextEdit)
        ):
            self.commitData.emit(editor)
            self.closeEditor.emit(editor)
            return True
        return super().eventFilter(editor, event)


class ScriptTable(QTableWidget):
    edited = pyqtSignal()
    line_chosen = pyqtSignal(float)

    def __init__(self) -> None:
        super().__init__(0, 3)
        self._lines: list[dict[str, Any]] = []
        self.playing_row = -1
        self._editable = True
        self.setHorizontalHeaderLabels(["Giờ", "Lời gốc", "Lời Việt"])
        self.setItemDelegate(RowDelegate(self))
        self.setItemDelegateForColumn(VIETNAMESE, LineEditorDelegate(self))
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setWordWrap(True)
        self.setShowGrid(False)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        rows, columns = self.verticalHeader(), self.horizontalHeader()
        assert rows is not None and columns is not None
        rows.hide()
        self._fit = QTimer(self)
        self._fit.setSingleShot(True)
        self._fit.timeout.connect(self.resizeRowsToContents)
        columns.sectionResized.connect(lambda *_sizes: self._fit.start(30))
        columns.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft)
        columns.setSectionResizeMode(TIME, QHeaderView.ResizeMode.ResizeToContents)
        columns.setSectionResizeMode(ORIGINAL, QHeaderView.ResizeMode.Stretch)
        columns.setSectionResizeMode(VIETNAMESE, QHeaderView.ResizeMode.Stretch)
        self.itemChanged.connect(self._changed)
        self.itemChanged.connect(lambda item: self.resizeRowToContents(item.row()))
        self.cellClicked.connect(self._clicked)

    def set_lines(self, lines: list[dict[str, Any]]) -> None:
        self.blockSignals(True)
        self._lines, self.playing_row = lines, -1
        self.setRowCount(len(lines))
        top = Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft
        for row, line in enumerate(lines):
            values = (format_time(line["start"]), line["original"], line["text"])
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setTextAlignment(top)
                if column != VIETNAMESE:
                    item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                else:
                    item.setToolTip("Bấm để sửa, Enter để lưu")
                if column == TIME:
                    item.setForeground(QBrush(QColor(TOKENS["accent_text"])))
                    item.setToolTip("Phát từ câu này")
                self.setItem(row, column, item)
        self.blockSignals(False)
        self.resizeRowsToContents()

    def texts(self) -> list[str]:
        return [str(line["text"]) for line in self._lines]

    def set_editable(self, editable: bool) -> None:
        self._editable = editable
        triggers = QAbstractItemView.EditTrigger
        self.setEditTriggers(
            triggers.AnyKeyPressed | triggers.EditKeyPressed
            if editable
            else triggers.NoEditTriggers
        )

    def follow(self, seconds: float) -> str:
        """Highlight the line spoken at this time and return its Vietnamese text."""
        row = next(
            (n for n, line in enumerate(self._lines) if line["start"] <= seconds < line["end"]), -1
        )
        if row != self.playing_row:
            self.playing_row = row
            if view := self.viewport():
                view.update()
            if row >= 0 and self.state() != QAbstractItemView.State.EditingState:
                self.scrollToItem(self.item(row, TIME))
        return str(self._lines[row]["text"]) if row >= 0 else ""

    def _changed(self, item: QTableWidgetItem) -> None:
        if item.column() == VIETNAMESE and item.text() != self._lines[item.row()]["text"]:
            self._lines[item.row()]["text"] = item.text()
            self.edited.emit()

    def _clicked(self, row: int, column: int) -> None:
        if column == TIME:
            self.line_chosen.emit(self._lines[row]["start"])
        elif column == VIETNAMESE and self._editable:
            self.editItem(self.item(row, column))
