# -*- coding: utf-8 -*-
"""
/***************************************************************************
 QPackage
                                 A QGIS plugin
 Save a QGIS project and its data (Shapefile or GeoPackage) in a new folder
                              -------------------
        begin                : 2017-10-04
        copyright            : (C) 2017 by CREASIG
                               (C) 2026 by AGAM
        email                : info@agam.org
 ***************************************************************************/

/***************************************************************************
 *                                                                         *
 *   This program is free software; you can redistribute it and/or modify  *
 *   it under the terms of the GNU General Public License as published by  *
 *   the Free Software Foundation; either version 2 of the License, or     *
 *   (at your option) any later version.                                   *
 *                                                                         *
 ***************************************************************************/
"""
import os.path

from qgis.PyQt.QtCore import QSettings, QTranslator, QCoreApplication
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction
from qgis.core import QgsProject

from .QPackage_dialog import QPackageDialog


class QPackage:
    """QGIS Plugin Implementation."""

    def __init__(self, iface):
        """:param iface: QGIS interface instance (QgsInterface)."""
        self.iface = iface
        self.plugin_dir = os.path.dirname(__file__)

        # Load the translation matching the QGIS locale, if any
        locale = str(QSettings().value('locale/userLocale') or 'en')[0:2]
        locale_path = os.path.join(
            self.plugin_dir, 'i18n', 'QPackage_{}.qm'.format(locale))
        if os.path.exists(locale_path):
            self.translator = QTranslator()
            self.translator.load(locale_path)
            QCoreApplication.installTranslator(self.translator)

        # The dialog is created after the translation is installed
        self.dlg = QPackageDialog(iface)
        self.action = None
        self.menu = self.tr('&QPackage')

    def tr(self, message):
        """Translate a string with the Qt translation API."""
        return QCoreApplication.translate('QPackage', message)

    def initGui(self):
        """Create the menu entry and toolbar icon."""
        icon = QIcon(os.path.join(self.plugin_dir, 'icon.png'))
        self.action = QAction(icon, self.tr('QPackage'), self.iface.mainWindow())
        self.action.triggered.connect(self.run)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu(self.menu, self.action)

    def unload(self):
        """Remove the menu entry and toolbar icon."""
        if self.action is not None:
            self.iface.removePluginMenu(self.menu, self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action = None

    def run(self):
        """Show the dialog."""
        self.dlg.chargerCouches()
        filename = QgsProject.instance().fileName()
        if filename:
            # works for .qgz and .qgs
            self.dlg._projectname.setText(
                os.path.splitext(os.path.basename(filename))[0])
        else:
            self.dlg._projectname.setText('project')
        self.dlg._progression.setValue(0)
        self.dlg.show()
        self.dlg.activateWindow()
        self.dlg.exec()
