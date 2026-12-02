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
from concurrent.futures import ThreadPoolExecutor

from qgis.PyQt import QtCore
from qgis.core import QgsFeedback, QgsTask, QgsVectorFileWriter

RASTER_SIDECARS = ('.tfw', '.wld', '.aux.xml', '.ovr', '.msk', '.prj', '.qml')
MAX_WORKERS = 4


def _tr(text):
    return QtCore.QCoreApplication.translate('QPackage', text)


def writer_enum(name):
    """Return a QgsVectorFileWriter enum member, whatever the QGIS version."""
    for scope in ('WriterError', 'ActionOnExistingFile'):
        holder = getattr(QgsVectorFileWriter, scope, None)
        if holder is not None and hasattr(holder, name):
            return getattr(holder, name)
    return getattr(QgsVectorFileWriter, name)


def _copy_if_changed(source, target):
    """Copy a file unless an identical one (size and modification time) is
    already there."""
    if os.path.isfile(target):
        s, t = os.stat(source), os.stat(target)
        if s.st_size == t.st_size and int(s.st_mtime) == int(t.st_mtime):
            return
    shutil.copy2(source, target)


class ExportTask(QgsTask):
    """Export vector layers and copy rasters without blocking the interface.

    Only plain data and *cloned* layers are used in the worker threads. The
    project itself is rewritten afterwards, in the main thread, by the
    callback given to the constructor.

    Shapefiles are independent files and are written in parallel (up to
    ``MAX_WORKERS`` at a time). A GeoPackage is a single file, so its layers
    are written one after the other.

    ``jobs`` is a list of dicts: ``id``, ``label``, ``base`` (file name
    without extension), ``kind`` ('vector' or 'raster'), ``layer`` (cloned
    vector layer) or ``source`` and ``provider`` (raster), ``ct``
    (coordinate transform or None).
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
        self._feedbacks = {}   # job id -> QgsFeedback
        self._progress = {job['id']: 0.0 for job in jobs}

    def cancel(self):
        for feedback in list(self._feedbacks.values()):
            feedback.cancel()
        super().cancel()

    # -- worker threads ------------------------------------------------
    def _report(self, job_id, value):
        self._progress[job_id] = value
        self.setProgress(sum(self._progress.values()) / max(len(self._progress), 1))

    def _process(self, job, first_in_gpkg=False):
        if self.isCanceled():
            return None
        try:
            if job['kind'] == 'vector':
                result = self._export_vector(job, first_in_gpkg)
            else:
                result = self._copy_raster(job)
        except Exception as exc:  # keep going with the other layers
            result = (None, None, str(exc))
        if self.isCanceled():
            return None
        self.results[job['id']] = result
        self._report(job['id'], 100.0)
        return result

    def run(self):
        if self.fmt == 'shp' and len(self.jobs) > 1:
            workers = min(MAX_WORKERS, os.cpu_count() or 2, len(self.jobs))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                list(pool.map(self._process, self.jobs))
        else:
            first_in_gpkg = True
            for job in self.jobs:
                result = self._process(job, first_in_gpkg)
                if result is not None and job['kind'] == 'vector' and result[2] is None:
                    first_in_gpkg = False
        if self.isCanceled():
            self.cancelled = True
            return False
        return True

    def _export_vector(self, job, first_in_gpkg):
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.fileEncoding = 'UTF-8'
        if job['ct'] is not None:
            options.ct = job['ct']

        feedback = QgsFeedback()
        self._feedbacks[job['id']] = feedback
        options.feedback = feedback
        feedback.progressChanged.connect(
            lambda value, job_id=job['id']: self._report(job_id, value))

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
        _copy_if_changed(source, target)
        src_dir = os.path.dirname(source)
        for side in RASTER_SIDECARS:
            # "name.tfw" and "name.tif.aux.xml" style side files
            for prefix, new_prefix in ((stem, job['base']),
                                       (stem + ext, job['base'] + ext)):
                side_src = os.path.join(src_dir, prefix + side)
                if os.path.isfile(side_src):
                    _copy_if_changed(
                        side_src, os.path.join(self.folder, new_prefix + side))
        return target, job['provider'], None

    # -- main thread ---------------------------------------------------
    def finished(self, result):
        self.callback(self)
