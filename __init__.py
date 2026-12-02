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

This script initializes the plugin, making it known to QGIS.
"""


def classFactory(iface):
    """Load the QPackage class from the QPackage module.

    :param iface: A QGIS interface instance.
    :type iface: QgsInterface
    """
    from .QPackage import QPackage
    return QPackage(iface)
