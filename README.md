# QPackage

QGIS plugin that copies a project **and its data** into a new folder, ready to be moved, archived or shared.

*Plugin QGIS qui copie un projet **et ses données** dans un nouveau dossier, prêt à être déplacé, archivé ou partagé.*

- Projects: `.qgz` (default) or `.qgs`
- Vector layers: ESRI Shapefile (one file per layer) or GeoPackage (one `.gpkg` for all layers)
- Rasters: file-based rasters are copied
- Optional reprojection of the vector layers to another CRS
- The open project is never modified

## Requirements

- QGIS 3.22 or later (declared compatible up to QGIS 4.x, see `metadata.txt`)

## Installation

1. Download the plugin ZIP.
2. In QGIS: *Plugins > Manage and Install Plugins > Install from ZIP*.
3. Enable **QPackage** in the *Installed* tab.

The ZIP must contain a single `QPackage` folder at its root.

## Usage

1. Open the project you want to package.
2. Click the **QPackage** icon (or *Plugins > QPackage*).
3. Click **Load layers of the current project**. The table shows each layer's type (the data is not read, so the list appears immediately). Valid vector and raster layers are checked by default; use **Select all** / **Select none** or the check boxes. Invalid or unsupported layers are greyed out, with the reason in a tooltip, and cannot be selected.
4. Choose the **destination folder** (type it, browse, or drag a folder onto the field). The last folder used is remembered.
5. Enter the **project name** (the default is the name of the open project).
6. Optional: choose a **CRS** from the list. Vector layers are reprojected on export. With *- Select CRS -*, each layer keeps its own CRS.
7. Choose the **vector format** (Shapefile or GeoPackage) and the **project format** (`.qgz` or `.qgs`). With GeoPackage, choose whether **all layers go in one GeoPackage** or **each layer in its own GeoPackage file**.
8. Click **Copy the layers**. A progress bar shows the export; the window stays responsive and **Cancel export** stops it.

At the end, **Open folder** in the result message opens the destination folder. It contains the new project and its data. Paths in the new project are stored relative to the project file (QGIS default), so the whole folder can be moved.

## Behaviour and limits

- **Shapefile**: one `.shp` per layer, named after the layer. Shapefile format limitations apply (for example field names are limited to 10 characters).
- **GeoPackage, all layers in one file**: one `<project name>.gpkg` containing one table per layer.
- **GeoPackage, one file per layer**: one `<layer name>.gpkg` per layer, each with one table named after the layer.
- **Order**: layers are exported one after the other, in the main QGIS thread (QGIS layers are not thread safe). QGIS itself cannot be used while the QPackage window is open.
- **File names**: characters not allowed in file names are replaced by `_`. Two layers with the same name get a numeric suffix.
- **Rasters**: local files are copied together with their usual side files (`.tfw`, `.wld`, `.aux.xml`, `.ovr`, `.msk`, `.prj`, `.qml`). A file already present in the destination with the same size and modification time is not copied again. Rasters that are not local files (WMS, XYZ…) are left unchanged in the new project and reported in the final message.
- **Temporary layers** (scratch/memory layers) are exported like other vector layers. A layer that cannot be found in the project snapshot is reported in the final message.
- **Unsupported layers**: layers that are neither vector nor raster (mesh, point cloud…) cannot be selected and are left unchanged in the new project.
- The project is read from a temporary snapshot of the open project, so unsaved changes are taken into account, and the open project keeps its file name and layers.
- Cancelling stops the export; files already written stay in the destination folder and no project file is written.
- Errors are listed in the final message and logged in the *QPackage* tab of the QGIS message log.

> Layer styles and other settings are carried by the project copy. Check the result in QGIS after packaging an important project.

## Development

```
QPackage/
  __init__.py                  plugin entry point (classFactory)
  QPackage.py                  menu, toolbar and dialog launch
  QPackage_dialog.py           dialog and project rewriting
  QPackage_export.py           export of the layers and rasters
  QPackage_dialog_base.ui      dialog layout
  ModeleListeCouches.py        layer list model
  i18n/                        translations (French)
  metadata.txt                 plugin metadata
```

The code uses `qgis.PyQt` so that it works with Qt5 and Qt6.

## Licence

GNU General Public License, version 2 or (at your choice) any later version. See [LICENSE](LICENSE).

Copyright (C) 2017 CREASIG, (C) 2026 AGAM.

## Contact

AGAM — <https://www.agam.org> — info@agam.org

Issues: <https://github.com/AGAM13002/QPackage/issues>
