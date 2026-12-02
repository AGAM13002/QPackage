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
import shutil
import tempfile

from qgis.PyQt import QtCore, QtWidgets, uic
from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsDataProvider,
    QgsMessageLog,
    QgsProject,
    QgsRasterLayer,
    QgsVectorFileWriter,
    QgsVectorLayer,
)

from .ModeleListeCouches import ModeleListeCouches

FORM_CLASS, _ = uic.loadUiType(os.path.join(
    os.path.dirname(__file__), 'QPackage_dialog_base.ui'))

LOG_TAG = 'QPackage'
RASTER_SIDECARS = ('.tfw', '.wld', '.aux.xml', '.ovr', '.msk', '.prj', '.qml')


def _tr(text):
    return QtCore.QCoreApplication.translate('QPackage', text)


def _writer_enum(name):
    """Return QgsVectorFileWriter enum member, whatever the QGIS version."""
    for scope in ('WriterError', 'ActionOnExistingFile'):
        holder = getattr(QgsVectorFileWriter, scope, None)
        if holder is not None and hasattr(holder, name):
            return getattr(holder, name)
    return getattr(QgsVectorFileWriter, name)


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


class QPackageDialog(QtWidgets.QDialog, FORM_CLASS):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.setupUi(self)
        self.label_3.hide()  # obsolete '(.qgs)' label, replaced by the format list

        # Extra options: data format and project format
        self._format_donnees = QtWidgets.QComboBox()
        self._format_donnees.addItem(_tr('ESRI Shapefile (.shp)'), 'shp')
        self._format_donnees.addItem(_tr('GeoPackage (.gpkg)'), 'gpkg')
        self._format_projet = QtWidgets.QComboBox()
        self._format_projet.addItem(_tr('QGIS project (.qgz)'), 'qgz')
        self._format_projet.addItem(_tr('QGIS project, text (.qgs)'), 'qgs')

        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(_tr('Vector format:')))
        row.addWidget(self._format_donnees)
        row.addWidget(QtWidgets.QLabel(_tr('Project format:')))
        row.addWidget(self._format_projet)
        row.addStretch(1)
        index = self.verticalLayout.indexOf(self.horizontalLayout_2) + 1
        self.verticalLayout.insertLayout(index, row)

    # Choose the destination directory
    def chercherRepertoire(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(
            self, _tr('Select destination directory'), self._repertoire.text())
        if folder:
            self._repertoire.setText(folder)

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
            items.append({
                'id': layer_id,
                'name': layer.name(),
                'checked': isinstance(layer, (QgsVectorLayer, QgsRasterLayer)),
            })
        self._tableau.setModel(ModeleListeCouches(items))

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

    # ------------------------------------------------------------------
    def _export_vector(self, layer, folder, base_name, fmt, dst_crs,
                       gpkg_path, first_in_gpkg):
        """Export one vector layer. Returns (new_source, error_message)."""
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.fileEncoding = 'UTF-8'
        if dst_crs is not None and dst_crs != layer.crs():
            options.ct = QgsCoordinateTransform(
                layer.crs(), dst_crs, QgsProject.instance())

        if fmt == 'gpkg':
            options.driverName = 'GPKG'
            options.layerName = base_name
            options.actionOnExistingFile = _writer_enum(
                'CreateOrOverwriteFile' if first_in_gpkg
                else 'CreateOrOverwriteLayer')
            target = gpkg_path
        else:
            options.driverName = 'ESRI Shapefile'
            target = os.path.join(folder, base_name + '.shp')

        result = QgsVectorFileWriter.writeAsVectorFormatV3(
            layer, target, QgsProject.instance().transformContext(), options)
        if result[0] != _writer_enum('NoError'):
            return None, result[1]

        if fmt == 'gpkg':
            return '{}|layername={}'.format(gpkg_path, base_name), None
        return target, None

    def _copy_raster(self, layer, folder, base_name):
        """Copy a file-based raster. Returns (new_source, error_message)."""
        source = layer.source().split('|')[0]
        if not os.path.isfile(source):
            return None, _tr('not a local file, left unchanged')
        stem, ext = os.path.splitext(os.path.basename(source))
        target = os.path.join(folder, base_name + ext)
        shutil.copy2(source, target)
        src_dir = os.path.dirname(source)
        for side in RASTER_SIDECARS:
            side_src = os.path.join(src_dir, stem + side)
            if os.path.isfile(side_src):
                shutil.copy2(side_src, os.path.join(folder, base_name + side))
            side_src = os.path.join(src_dir, stem + ext + side)
            if os.path.isfile(side_src):
                shutil.copy2(side_src, os.path.join(folder, base_name + ext + side))
        return target, None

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

    # ------------------------------------------------------------------
    def copierCouches(self):
        folder = self._repertoire.text().strip()
        if not folder:
            QtWidgets.QMessageBox.critical(
                self, _tr('QPackage'), _tr('You must choose the destination directory'))
            return
        os.makedirs(folder, exist_ok=True)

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

        snapshot = self._snapshot_project()
        if snapshot is None:
            QtWidgets.QMessageBox.critical(
                self, _tr('QPackage'), _tr('Unable to read the current project'))
            return
        new_project = QgsProject()
        try:
            ok = new_project.read(snapshot)
        finally:
            try:
                os.remove(snapshot)
            except OSError:
                pass
        if not ok:
            QtWidgets.QMessageBox.critical(
                self, _tr('QPackage'), _tr('Unable to read the current project'))
            return

        self._progression.setValue(0)
        step = 100.0 / len(selected)
        done = 0
        errors = []
        used_names = set()
        first_in_gpkg = True

        for layer_id in selected:
            src_layer = QgsProject.instance().mapLayer(layer_id)
            new_layer = new_project.mapLayer(layer_id)
            if src_layer is None:
                continue
            label = src_layer.name()
            if new_layer is None:
                errors.append('{}: {}'.format(
                    label, _tr('layer not stored in the project (temporary layer?)')))
                continue
            base = _unique(_safe_name(label), used_names)

            if isinstance(src_layer, QgsVectorLayer):
                new_source, err = self._export_vector(
                    src_layer, folder, base, fmt, dst_crs, gpkg_path, first_in_gpkg)
                if err is None:
                    first_in_gpkg = False
                    new_layer.setDataSource(
                        new_source, label, 'ogr', QgsDataProvider.ProviderOptions())
                    if dst_crs is not None:
                        new_layer.setCrs(dst_crs)
            elif isinstance(src_layer, QgsRasterLayer):
                new_source, err = self._copy_raster(src_layer, folder, base)
                if err is None:
                    new_layer.setDataSource(
                        new_source, label, src_layer.providerType(),
                        QgsDataProvider.ProviderOptions())
            else:
                err = _tr('unsupported layer type')

            if err is not None:
                errors.append('{}: {}'.format(label, err))
                _log('{}: {}'.format(label, err))
            done += 1
            self._progression.setValue(int(done * step))
            QtWidgets.QApplication.processEvents()

        if dst_crs is not None:
            new_project.setCrs(dst_crs)

        # Paths are stored relative to the project file (QGIS default)
        if not new_project.write(project_path):
            QtWidgets.QMessageBox.critical(
                self, _tr('QPackage'),
                _tr('Unable to write the project:') + '\n' + project_path)
            return

        self._progression.setValue(100)
        message = _tr('Project and data saved in:') + '\n' + folder
        if errors:
            message += '\n\n' + _tr('Problems:') + '\n' + '\n'.join(errors)
            QtWidgets.QMessageBox.warning(self, _tr('QPackage'), message)
        else:
            QtWidgets.QMessageBox.information(self, _tr('QPackage'), message)
