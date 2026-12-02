# -*- coding: utf-8 -*-
"""
/***************************************************************************
 QPackageExport
                                 A QGIS plugin
 Copy the layers of a project to a new folder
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

from qgis.PyQt import QtCore
from qgis.core import QgsFeedback, QgsVectorFileWriter

RASTER_SIDECARS = ('.tfw', '.wld', '.aux.xml', '.ovr', '.msk', '.prj', '.qml')
CHUNK = 4 * 1024 * 1024


def _tr(text):
    return QtCore.QCoreApplication.translate('QPackage', text)


def writer_enum(name):
    """Return a QgsVectorFileWriter enum member, whatever the QGIS version."""
    for scope in ('WriterError', 'ActionOnExistingFile'):
        holder = getattr(QgsVectorFileWriter, scope, None)
        if holder is not None and hasattr(holder, name):
            return getattr(holder, name)
    return getattr(QgsVectorFileWriter, name)


class Exporter:
    """Export vector layers and copy rasters, one after the other.

    Everything runs in the main thread (QGIS layers are not thread safe).
    The interface stays responsive because ``progress`` is called often
    (QGIS reports the progress of each layer about once per percent, and
    raster files are copied in chunks): the caller updates its progress bar
    and processes pending events there. ``cancel()`` may be called at any
    time, typically from a button handled during one of these events.

    ``jobs`` is a list of dicts: ``id``, ``label``, ``base`` (file name
    without extension), ``kind`` ('vector' or 'raster'), ``layer`` (vector
    layer), ``ct`` (coordinate transform or None), ``source`` and
    ``provider`` (raster).
    """

    def __init__(self, jobs, folder, fmt, gpkg_path, transform_context,
                 progress=None, gpkg_mode='single'):
        self.jobs = jobs
        self.folder = folder
        self.fmt = fmt
        self.gpkg_path = gpkg_path
        # 'single': all layers in gpkg_path; 'separate': one .gpkg per layer
        self.gpkg_mode = gpkg_mode
        self.transform_context = transform_context
        self.progress = progress
        self.results = {}      # job id -> (new_source, new_provider, error)
        self.cancelled = False
        self.context = None    # free slot for the caller
        self._feedback = None

    def cancel(self):
        self.cancelled = True
        if self._feedback is not None:
            self._feedback.cancel()

    def _report(self, index, fraction):
        if self.progress is not None:
            self.progress(100.0 * (index + fraction) / len(self.jobs))

    def run(self):
        """Process every job. Returns False if the export was cancelled."""
        first_in_gpkg = True
        for index, job in enumerate(self.jobs):
            if self.cancelled:
                break
            try:
                if job['kind'] == 'vector':
                    result = self._export_vector(job, index, first_in_gpkg)
                else:
                    result = self._copy_raster(job, index)
            except Exception as exc:  # keep going with the other layers
                result = (None, None, str(exc))
            if self.cancelled:
                break
            if job['kind'] == 'vector' and result[2] is None:
                first_in_gpkg = False
            self.results[job['id']] = result
            self._report(index, 1.0)
        return not self.cancelled

    def _export_vector(self, job, index, first_in_gpkg):
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.fileEncoding = 'UTF-8'
        if job['ct'] is not None:
            options.ct = job['ct']

        feedback = QgsFeedback()
        self._feedback = feedback
        options.feedback = feedback
        feedback.progressChanged.connect(
            lambda value: self._report(index, value / 100.0))

        if self.fmt == 'gpkg':
            options.driverName = 'GPKG'
            options.layerName = job['base']
            if self.gpkg_mode == 'separate':
                target = os.path.join(self.folder, job['base'] + '.gpkg')
                new_file = True
            else:
                target = self.gpkg_path
                new_file = first_in_gpkg
            options.actionOnExistingFile = writer_enum(
                'CreateOrOverwriteFile' if new_file else 'CreateOrOverwriteLayer')
        else:
            options.driverName = 'ESRI Shapefile'
            target = os.path.join(self.folder, job['base'] + '.shp')

        try:
            result = QgsVectorFileWriter.writeAsVectorFormatV3(
                job['layer'], target, self.transform_context, options)
        finally:
            self._feedback = None
        if self.cancelled:
            return None, None, None
        if result[0] != writer_enum('NoError'):
            return None, None, result[1]

        if self.fmt == 'gpkg':
            return '{}|layername={}'.format(target, job['base']), 'ogr', None
        return target, 'ogr', None

    def _copy_file(self, source, target, index):
        """Copy a file in chunks unless an identical one (size and
        modification time) is already there."""
        stat = os.stat(source)
        if os.path.isfile(target):
            old = os.stat(target)
            if old.st_size == stat.st_size and int(old.st_mtime) == int(stat.st_mtime):
                return
        done = 0
        with open(source, 'rb') as src, open(target, 'wb') as dst:
            while True:
                if self.cancelled:
                    break
                block = src.read(CHUNK)
                if not block:
                    break
                dst.write(block)
                done += len(block)
                if stat.st_size:
                    self._report(index, done / stat.st_size)
        if self.cancelled:
            try:
                os.remove(target)
            except OSError:
                pass
            return
        os.utime(target, (stat.st_atime, stat.st_mtime))

    def _copy_raster(self, job, index):
        source = job['source'].split('|')[0]
        if not os.path.isfile(source):
            return None, None, _tr('not a local file, left unchanged')
        stem, ext = os.path.splitext(os.path.basename(source))
        target = os.path.join(self.folder, job['base'] + ext)
        self._copy_file(source, target, index)
        src_dir = os.path.dirname(source)
        for side in RASTER_SIDECARS:
            # "name.tfw" and "name.tif.aux.xml" style side files
            for prefix, new_prefix in ((stem, job['base']),
                                       (stem + ext, job['base'] + ext)):
                side_src = os.path.join(src_dir, prefix + side)
                if os.path.isfile(side_src):
                    self._copy_file(
                        side_src, os.path.join(self.folder, new_prefix + side), index)
        return target, job['provider'], None
