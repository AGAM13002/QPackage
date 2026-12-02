# -*- coding: utf-8 -*-
"""
/***************************************************************************
 QPackageTask
                                 A QGIS plugin
 Background task that copies the layers of a project to a new folder
                             -------------------
        begin                : 2026-12-02
        copyright            : (C) 2026 by AGAM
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
import os
import shutil

from qgis.PyQt import QtCore
from qgis.core import QgsFeedback, QgsTask, QgsVectorFileWriter

RASTER_SIDECARS = ('.tfw', '.wld', '.aux.xml', '.ovr', '.msk', '.prj', '.qml')


def _tr(text):
    return QtCore.QCoreApplication.translate('QPackage', text)


def writer_enum(name):
    """Return a QgsVectorFileWriter enum member, whatever the QGIS version."""
    for scope in ('WriterError', 'ActionOnExistingFile'):
        holder = getattr(QgsVectorFileWriter, scope, None)
        if holder is not None and hasattr(holder, name):
            return getattr(holder, name)
    return getattr(QgsVectorFileWriter, name)


class ExportTask(QgsTask):
    """Export vector layers and copy rasters without blocking the interface.

    Only plain data and *cloned* layers are used in the worker thread. The
    project itself is rewritten afterwards, in the main thread, by the
    callback given to the constructor.

    ``jobs`` is a list of dicts: ``id``, ``label``, ``base`` (file name
    without extension), ``kind`` ('vector' or 'raster'), ``layer`` (cloned
    vector layer) or ``source`` (raster path), ``ct`` (coordinate transform
    or None).
    """

    def __init__(self, description, jobs, folder, fmt, gpkg_path,
                 transform_context, callback):
        can_cancel = getattr(QgsTask, 'CanCancel', None)
        if can_cancel is None:  # scoped enum (QGIS 4)
            can_cancel = QgsTask.Flag.CanCancel
        super().__init__(description, can_cancel)
        self.jobs = jobs
        self.folder = folder
        self.fmt = fmt
        self.gpkg_path = gpkg_path
        self.transform_context = transform_context
        self.callback = callback
        self.results = {}      # job id -> (new_source, new_provider, error)
        self.cancelled = False
        self.context = None    # free slot for the caller
        self._feedback = QgsFeedback()

    def cancel(self):
        self._feedback.cancel()
        super().cancel()

    # -- worker thread -------------------------------------------------
    def run(self):
        total = len(self.jobs)
        first_in_gpkg = True
        for index, job in enumerate(self.jobs):
            if self.isCanceled():
                self.cancelled = True
                return False
            try:
                if job['kind'] == 'vector':
                    result = self._export_vector(job, index, total, first_in_gpkg)
                    if result[2] is None:
                        first_in_gpkg = False
                else:
                    result = self._copy_raster(job)
            except Exception as exc:  # keep going with the other layers
                result = (None, None, str(exc))
            if self.isCanceled():
                self.cancelled = True
                return False
            self.results[job['id']] = result
            self.setProgress(100.0 * (index + 1) / total)
        return True

    def _export_vector(self, job, index, total, first_in_gpkg):
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.fileEncoding = 'UTF-8'
        if job['ct'] is not None:
            options.ct = job['ct']

        # one feedback per layer, so progress callbacks do not accumulate
        feedback = QgsFeedback()
        self._feedback = feedback
        options.feedback = feedback
        feedback.progressChanged.connect(
            lambda value, i=index: self.setProgress(
                100.0 * (i + value / 100.0) / total))

        if self.fmt == 'gpkg':
            options.driverName = 'GPKG'
            options.layerName = job['base']
            options.actionOnExistingFile = writer_enum(
                'CreateOrOverwriteFile' if first_in_gpkg
                else 'CreateOrOverwriteLayer')
            target = self.gpkg_path
        else:
            options.driverName = 'ESRI Shapefile'
            target = os.path.join(self.folder, job['base'] + '.shp')

        result = QgsVectorFileWriter.writeAsVectorFormatV3(
            job['layer'], target, self.transform_context, options)
        if result[0] != writer_enum('NoError'):
            return None, None, result[1]

        if self.fmt == 'gpkg':
            return '{}|layername={}'.format(self.gpkg_path, job['base']), 'ogr', None
        return target, 'ogr', None

    def _copy_raster(self, job):
        source = job['source'].split('|')[0]
        if not os.path.isfile(source):
            return None, None, _tr('not a local file, left unchanged')
        stem, ext = os.path.splitext(os.path.basename(source))
        target = os.path.join(self.folder, job['base'] + ext)
        shutil.copy2(source, target)
        src_dir = os.path.dirname(source)
        for side in RASTER_SIDECARS:
            for prefix in (stem, stem + ext):
                side_src = os.path.join(src_dir, prefix + side)
                if os.path.isfile(side_src):
                    shutil.copy2(side_src, os.path.join(
                        self.folder, job['base'] + (ext if prefix != stem else '') + side))
        return target, job['provider'], None

    # -- main thread ---------------------------------------------------
    def finished(self, result):
        self.callback(self)
