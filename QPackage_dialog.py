# -*- coding: utf-8 -*-
"""
/***************************************************************************
 QPackageDialog
                                 A QGIS plugin
 Save a QGIS project and its data (Shapefile or GeoPackage) in a new folder
                             -------------------
        begin                : 2017-10-04
        copyright            : (C) 2017 by CREASIG
                               (C) 2026 by AGAM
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
import os
import re
import tempfile

from qgis.PyQt import QtCore, QtGui, QtWidgets, uic
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsDataProvider,
    QgsMessageLog,
    QgsProject,
    QgsRasterLayer,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.gui import QgsFileWidget

from .ModeleListeCouches import ModeleListeCouches
from .QPackage_export import Exporter

FORM_CLASS, _ = uic.loadUiType(os.path.join(
    os.path.dirname(__file__), 'QPackage_dialog_base.ui'))

LOG_TAG = 'QPackage'
SETTINGS_LAST_FOLDER = 'QPackage/lastFolder'


def _tr(text):
    return QtCore.QCoreApplication.translate('QPackage', text)


def _safe_name(name):
    """File-system friendly name."""
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', '_', name).strip('._')
    return cleaned or 'layer'


def _unique(name, used):
    candidate, i = name, 1
    while candidate.lower() in used:
        i += 1
        candidate = '{}_{}'.format(name, i)
    used.add(candidate.lower())
    return candidate


def _log(message):
    QgsMessageLog.logMessage(message, LOG_TAG)


def _read_project(project, path):
    """Read a project file with flags that speed it up (layouts are useless
    here and layer metadata can be trusted). If the flags are not available
    in this QGIS version, fall back to a plain read."""
    try:
        holder = getattr(QgsProject, 'ReadFlag', None)
        value = 0
        for name in ('FlagTrustLayerMetadata', 'FlagDontLoadLayouts'):
            flag = getattr(holder, name, None)
            if flag is None:
                flag = getattr(QgsProject, name, None)
            if flag is not None:
                value |= int(flag)
        flags = QgsProject.ReadFlags(value) if value else None
    except Exception:
        flags = None
    if flags is None:
        return project.read(path)
    try:
        return project.read(path, flags)
    except TypeError:
        return project.read(path)


def _describe_layer(layer):
    """Return (type label, reason it cannot be selected or '', selectable).

    Only cheap properties are read: the data itself (feature count...) is
    never touched, so the list appears immediately even with large layers.
    """
    if isinstance(layer, QgsVectorLayer):
        try:
            geometry = QgsWkbTypes.geometryDisplayString(layer.geometryType())
        except Exception:
            geometry = ''
        label = {
            'Point': _tr('Vector (point)'),
            'Line': _tr('Vector (line)'),
            'Polygon': _tr('Vector (polygon)'),
            'Null': _tr('Table (no geometry)'),
        }.get(geometry, _tr('Vector'))
        if not layer.isValid():
            return label, _tr('invalid layer'), False
        return label, '', True
    if isinstance(layer, QgsRasterLayer):
        if not layer.isValid():
            return _tr('Raster'), _tr('invalid layer'), False
        return _tr('Raster'), '', True
    return _tr('Other'), _tr('not supported'), False


class QPackageDialog(QtWidgets.QDialog, FORM_CLASS):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self._exporter = None
        self.setupUi(self)
        self.label_3.hide()  # obsolete '(.qgs)' label, replaced by the format list

        # Destination folder: QGIS file widget (line edit, browse button,
        # drag and drop) instead of a bare line edit
        self._repertoire.hide()
        self._repertoire_boutton.hide()
        self._dossier = QgsFileWidget()
        storage = getattr(QgsFileWidget, 'GetDirectory', None)
        if storage is None:  # scoped enum (QGIS 4)
            storage = QgsFileWidget.StorageMode.GetDirectory
        self._dossier.setStorageMode(storage)
        self._dossier.setDialogTitle(_tr('Select destination directory'))
        self._dossier.setFilePath(
            str(QtCore.QSettings().value(SETTINGS_LAST_FOLDER, '') or ''))
        self.horizontalLayout.insertWidget(0, self._dossier, 1)

        # Select all / none
        self._tout = QtWidgets.QPushButton(_tr('Select all'))
        self._rien = QtWidgets.QPushButton(_tr('Select none'))
        self._tout.clicked.connect(lambda: self._set_all(True))
        self._rien.clicked.connect(lambda: self._set_all(False))
        bar = QtWidgets.QHBoxLayout()
        bar.addWidget(self._tout)
        bar.addWidget(self._rien)
        bar.addStretch(1)
        self.verticalLayout.insertLayout(
            self.verticalLayout.indexOf(self.horizontalLayout_3) + 1, bar)

        self._tableau.setSortingEnabled(False)
        self._tableau.verticalHeader().hide()
        self._tableau.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)

        # Extra options: data format and project format
        self._format_donnees = QtWidgets.QComboBox()
        self._format_donnees.addItem(_tr('ESRI Shapefile (.shp)'), 'shp')
        self._format_donnees.addItem(_tr('GeoPackage (.gpkg)'), 'gpkg')
        self._format_projet = QtWidgets.QComboBox()
        self._format_projet.addItem(_tr('QGIS project (.qgz)'), 'qgz')
        self._format_projet.addItem(_tr('QGIS project, text (.qgs)'), 'qgs')

        # GeoPackage only: one file for all layers, or one file per layer
        self._mode_gpkg = QtWidgets.QComboBox()
        self._mode_gpkg.addItem(_tr('All layers in one GeoPackage'), 'single')
        self._mode_gpkg.addItem(_tr('One GeoPackage per layer'), 'separate')
        self._label_mode_gpkg = QtWidgets.QLabel(_tr('GeoPackage:'))
        self._format_donnees.currentIndexChanged.connect(self._update_gpkg_mode)

        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(_tr('Vector format:')))
        row.addWidget(self._format_donnees)
        row.addWidget(QtWidgets.QLabel(_tr('Project format:')))
        row.addWidget(self._format_projet)
        row.addStretch(1)
        row2 = QtWidgets.QHBoxLayout()
        row2.addWidget(self._label_mode_gpkg)
        row2.addWidget(self._mode_gpkg)
        row2.addStretch(1)
        index = self.verticalLayout.indexOf(self.horizontalLayout_2) + 1
        self.verticalLayout.insertLayout(index, row)
        self.verticalLayout.insertLayout(index + 1, row2)
        self._update_gpkg_mode()

        # Cancel button, enabled while an export is running
        self._annuler = QtWidgets.QPushButton(_tr('Cancel export'))
        self._annuler.setEnabled(False)
        self._annuler.clicked.connect(self._cancel_export)
        self.verticalLayout.addWidget(self._annuler)

        self.resize(max(self.width(), 640), max(self.height(), 560))

    def _update_gpkg_mode(self):
        is_gpkg = self._format_donnees.currentData() == 'gpkg'
        self._label_mode_gpkg.setEnabled(is_gpkg)
        self._mode_gpkg.setEnabled(is_gpkg)

    def chercherRepertoire(self):
        """Kept because the .ui file connects the (hidden) legacy browse
        button to this slot."""
        self._dossier.openFileDialog()

    def _destination(self):
        return self._dossier.filePath().strip()

    def _set_all(self, checked):
        model = self._tableau.model()
        if model is not None:
            model.setAllChecked(checked)

    # Load layers of the current project
    def chargerCouches(self):
        self._listeprojections.clear()
        self._listeprojections.addItem(_tr('- Select CRS -'), None)
        recent = QtCore.QSettings().value('UI/recentProjectionsAuthId')
        if recent:
            if isinstance(recent, str):
                recent = [recent]
            for authid in recent:
                crs = QgsCoordinateReferenceSystem(authid)
                if crs.isValid():
                    self._listeprojections.addItem(
                        '{} - {}'.format(authid, crs.description()), authid)

        items = []
        for layer_id, layer in QgsProject.instance().mapLayers().items():
            layer_type, reason, selectable = _describe_layer(layer)
            items.append({
                'id': layer_id,
                'name': layer.name(),
                'type': layer_type,
                'reason': reason,
                'selectable': selectable,
                'checked': selectable,
            })
        self._tableau.setModel(ModeleListeCouches(items))
        header = self._tableau.horizontalHeader()
        header.setStretchLastSection(False)
        resize = QtWidgets.QHeaderView.ResizeMode
        header.setSectionResizeMode(0, resize.Stretch)
        header.setSectionResizeMode(1, resize.ResizeToContents)

    def _selected_crs(self):
        """Destination CRS chosen by the user, or None to keep each layer's."""
        authid = self._listeprojections.currentData()
        if authid:
            return QgsCoordinateReferenceSystem(authid)
        text = self._listeprojections.currentText().strip()
        if text and text != _tr('- Select CRS -'):
            crs = QgsCoordinateReferenceSystem(text.split(' ')[0])
            if crs.isValid():
                return crs
        return None

    def _snapshot_project(self):
        """Write the current project (with unsaved changes) to a temporary
        file and return its path. The open project keeps its file name."""
        project = QgsProject.instance()
        old_name = project.fileName()
        was_dirty = project.isDirty()
        tmp_dir = os.path.dirname(old_name) if old_name and os.path.isdir(
            os.path.dirname(old_name)) else tempfile.mkdtemp(prefix='qpackage_')
        tmp_path = os.path.join(tmp_dir, '.qpackage_snapshot.qgz')
        try:
            if not project.write(tmp_path):
                return None
        finally:
            project.setFileName(old_name)
            project.setDirty(was_dirty)
        return tmp_path

    def _set_running(self, running):
        for widget in (self._charger, self._copy, self._tableau, self._dossier,
                       self._projectname, self._listeprojections,
                       self._format_donnees, self._format_projet,
                       self._tout, self._rien):
            widget.setEnabled(not running)
        if running:
            self._label_mode_gpkg.setEnabled(False)
            self._mode_gpkg.setEnabled(False)
        else:
            self._update_gpkg_mode()
        self._annuler.setEnabled(running)

    def _on_progress(self, value):
        """Called often during the export: update the bar and keep the window
        responsive (the export runs in the main thread)."""
        self._progression.setValue(int(value))
        QtWidgets.QApplication.processEvents()

    def _cancel_export(self):
        if self._exporter is not None:
            self._exporter.cancel()

    def reject(self):
        # Closing the dialog during an export cancels it
        self._cancel_export()
        super().reject()

    # ------------------------------------------------------------------
    def copierCouches(self):
        if self._exporter is not None:
            return
        folder = self._destination()
        if not folder:
            QtWidgets.QMessageBox.critical(
                self, _tr('QPackage'), _tr('You must choose the destination directory'))
            return
        os.makedirs(folder, exist_ok=True)
        QtCore.QSettings().setValue(SETTINGS_LAST_FOLDER, folder)

        model = self._tableau.model()
        selected = model.getSelectedIds() if model else []
        if not selected:
            QtWidgets.QMessageBox.warning(
                self, _tr('QPackage'), _tr('No layer selected'))
            return

        fmt = self._format_donnees.currentData()
        proj_ext = self._format_projet.currentData()
        dst_crs = self._selected_crs()

        project_name = self._projectname.text().strip()
        project_name = re.sub(r'\.(qgz|qgs)$', '', project_name, flags=re.I)
        project_name = _safe_name(project_name or 'project')
        project_path = os.path.join(folder, project_name + '.' + proj_ext)
        gpkg_path = os.path.join(folder, project_name + '.gpkg')

        # Copy of the project, rewritten at the end of the export
        snapshot = self._snapshot_project()
        if snapshot is None:
            QtWidgets.QMessageBox.critical(
                self, _tr('QPackage'), _tr('Unable to read the current project'))
            return
        new_project = QgsProject()
        try:
            ok = _read_project(new_project, snapshot)
        finally:
            try:
                os.remove(snapshot)
            except OSError:
                pass
        if not ok:
            QtWidgets.QMessageBox.critical(
                self, _tr('QPackage'), _tr('Unable to read the current project'))
            return

        # Build the export jobs
        jobs, errors, used_names = [], [], set()
        for layer_id in selected:
            src_layer = QgsProject.instance().mapLayer(layer_id)
            if src_layer is None:
                continue
            label = src_layer.name()
            if new_project.mapLayer(layer_id) is None:
                errors.append('{}: {}'.format(
                    label, _tr('layer not stored in the project (temporary layer?)')))
                continue
            job = {'id': layer_id, 'label': label,
                   'base': _unique(_safe_name(label), used_names)}
            if isinstance(src_layer, QgsVectorLayer):
                job['kind'] = 'vector'
                job['layer'] = src_layer
                job['ct'] = None
                if dst_crs is not None and dst_crs != src_layer.crs():
                    job['ct'] = QgsCoordinateTransform(
                        src_layer.crs(), dst_crs, QgsProject.instance())
            elif isinstance(src_layer, QgsRasterLayer):
                job['kind'] = 'raster'
                job['source'] = src_layer.source()
                job['provider'] = src_layer.providerType()
            else:
                errors.append('{}: {}'.format(label, _tr('unsupported layer type')))
                continue
            jobs.append(job)

        if not jobs:
            QtWidgets.QMessageBox.warning(
                self, _tr('QPackage'),
                _tr('Problems:') + '\n' + '\n'.join(errors))
            return

        exporter = Exporter(
            jobs, folder, fmt, gpkg_path,
            QgsProject.instance().transformContext(), self._on_progress,
            self._mode_gpkg.currentData())
        exporter.context = {
            'new_project': new_project, 'project_path': project_path,
            'folder': folder, 'dst_crs': dst_crs, 'errors': errors}
        self._exporter = exporter
        self._progression.setValue(0)
        self._set_running(True)
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
        try:
            exporter.run()
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self._export_finished(exporter)

    def _export_finished(self, task):
        """Rewrite the project copy once the export has ended."""
        self._exporter = None
        self._set_running(False)
        ctx = task.context
        new_project = ctx['new_project']
        errors = list(ctx['errors'])

        if task.cancelled:
            self._progression.setValue(0)
            QtWidgets.QMessageBox.warning(
                self, _tr('QPackage'),
                _tr('Export cancelled. Files already written were left in:')
                + '\n' + ctx['folder'])
            return

        for job in task.jobs:
            new_source, provider, err = task.results.get(
                job['id'], (None, None, _tr('export failed')))
            if err is not None:
                errors.append('{}: {}'.format(job['label'], err))
                _log('{}: {}'.format(job['label'], err))
                continue
            new_layer = new_project.mapLayer(job['id'])
            if new_layer is None:
                continue
            new_layer.setDataSource(
                new_source, job['label'], provider,
                QgsDataProvider.ProviderOptions())
            if job['kind'] == 'vector' and ctx['dst_crs'] is not None:
                new_layer.setCrs(ctx['dst_crs'])

        if ctx['dst_crs'] is not None:
            new_project.setCrs(ctx['dst_crs'])

        # Paths are stored relative to the project file (QGIS default)
        if not new_project.write(ctx['project_path']):
            QtWidgets.QMessageBox.critical(
                self, _tr('QPackage'),
                _tr('Unable to write the project:') + '\n' + ctx['project_path'])
            return

        self._progression.setValue(100)
        self._show_result(ctx['folder'], errors)

    def _show_result(self, folder, errors):
        message = _tr('Project and data saved in:') + '\n' + folder
        icon = QtWidgets.QMessageBox.Icon.Information
        if errors:
            message += '\n\n' + _tr('Problems:') + '\n' + '\n'.join(errors)
            icon = QtWidgets.QMessageBox.Icon.Warning
        box = QtWidgets.QMessageBox(icon, _tr('QPackage'), message,
                                    QtWidgets.QMessageBox.StandardButton.Ok, self)
        open_button = box.addButton(
            _tr('Open folder'), QtWidgets.QMessageBox.ButtonRole.ActionRole)
        box.exec()
        if box.clickedButton() is open_button:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(folder))
