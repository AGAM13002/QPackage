# -*- coding: utf-8 -*-
"""Table model listing the project layers with a check box (Qt5 / Qt6)."""
from qgis.PyQt import QtCore, QtGui

Qt = QtCore.Qt


class ModeleListeCouches(QtCore.QAbstractTableModel):
    """One row per layer. Each item is a dict: {'id', 'name', 'checked'}."""

    def __init__(self, items, parent=None):
        super().__init__(parent)
        self._items = items

    def columnCount(self, parent=QtCore.QModelIndex()):
        return 1

    def rowCount(self, parent=QtCore.QModelIndex()):
        return len(self._items)

    def flags(self, index):
        return (Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsUserCheckable
                | Qt.ItemFlag.ItemIsSelectable)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if (role == Qt.ItemDataRole.DisplayRole
                and orientation == Qt.Orientation.Horizontal):
            return self.tr("Layer name")
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        item = self._items[index.row()]
        if role == Qt.ItemDataRole.CheckStateRole:
            return (Qt.CheckState.Checked if item['checked']
                    else Qt.CheckState.Unchecked)
        if role == Qt.ItemDataRole.FontRole:
            font = QtGui.QFont()
            font.setBold(item['checked'])
            return font
        if role == Qt.ItemDataRole.DisplayRole:
            return item['name']
        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if index.isValid() and role == Qt.ItemDataRole.CheckStateRole:
            # value is an int in PyQt5 and an enum in PyQt6
            checked = value == Qt.CheckState.Checked or value == 2
            self._items[index.row()]['checked'] = bool(checked)
            self.dataChanged.emit(index, index)
            return True
        return False

    def getDonnees(self):
        return self._items

    def getSelectedIds(self):
        return [i['id'] for i in self._items if i['checked']]
