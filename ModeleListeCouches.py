# -*- coding: utf-8 -*-
"""Table model listing the project layers with a check box (Qt5 / Qt6)."""
from qgis.PyQt import QtCore, QtGui

Qt = QtCore.Qt

COL_NAME, COL_TYPE, COL_COUNT, COL_STATUS = range(4)


class ModeleListeCouches(QtCore.QAbstractTableModel):
    """One row per layer. Each item is a dict:
    ``id``, ``name``, ``type``, ``count`` (int, -1 if unknown, None if not
    applicable), ``status`` (empty when the layer is fine), ``checked``,
    ``selectable``."""

    def __init__(self, items, parent=None):
        super().__init__(parent)
        self._items = items

    def columnCount(self, parent=QtCore.QModelIndex()):
        return 4

    def rowCount(self, parent=QtCore.QModelIndex()):
        return len(self._items)

    def flags(self, index):
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.column() == COL_NAME and self._items[index.row()]['selectable']:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        if not self._items[index.row()]['selectable']:
            flags &= ~Qt.ItemFlag.ItemIsEnabled
        return flags

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if (role == Qt.ItemDataRole.DisplayRole
                and orientation == Qt.Orientation.Horizontal):
            return (self.tr("Layer name"), self.tr("Type"),
                    self.tr("Features"), self.tr("Status"))[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        item = self._items[index.row()]
        col = index.column()
        if role == Qt.ItemDataRole.CheckStateRole and col == COL_NAME:
            if not item['selectable']:
                return None
            return (Qt.CheckState.Checked if item['checked']
                    else Qt.CheckState.Unchecked)
        if role == Qt.ItemDataRole.FontRole and col == COL_NAME:
            font = QtGui.QFont()
            font.setBold(item['checked'])
            return font
        if role == Qt.ItemDataRole.ForegroundRole and col == COL_STATUS and item['status']:
            return QtGui.QBrush(QtGui.QColor('#c0392b'))
        if role == Qt.ItemDataRole.TextAlignmentRole and col == COL_COUNT:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.DisplayRole:
            if col == COL_NAME:
                return item['name']
            if col == COL_TYPE:
                return item['type']
            if col == COL_COUNT:
                count = item['count']
                if count is None:
                    return ''
                return '{:,}'.format(count).replace(',', ' ') if count >= 0 else '?'
            if col == COL_STATUS:
                return item['status']
        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if (index.isValid() and role == Qt.ItemDataRole.CheckStateRole
                and index.column() == COL_NAME
                and self._items[index.row()]['selectable']):
            # value is an int in PyQt5 and an enum in PyQt6
            checked = value == Qt.CheckState.Checked or value == 2
            self._items[index.row()]['checked'] = bool(checked)
            self.dataChanged.emit(index, index)
            return True
        return False

    def setAllChecked(self, checked):
        """Check or uncheck every selectable layer."""
        if not self._items:
            return
        for item in self._items:
            if item['selectable']:
                item['checked'] = checked
        self.dataChanged.emit(
            self.index(0, 0), self.index(len(self._items) - 1, 0))

    def getDonnees(self):
        return self._items

    def getSelectedIds(self):
        return [i['id'] for i in self._items if i['checked'] and i['selectable']]
