# LiDAR Elevation Toolkit

Professional Python tools for finding public LiDAR data and producing GIS-ready DSM, DTM, and DEM elevation products.

## Purpose

The LiDAR Elevation Toolkit was built to turn public LiDAR sources and raw point clouds into practical geospatial deliverables. Raw `.las` and `.laz` files are not always convenient for day-to-day GIS work: they are large, point-based, and depend heavily on classification quality. This project provides a repeatable command-line workflow for:

- locating LiDARBC data by coordinate,
- downloading selected public point clouds when requested,
- generating DSM, DTM, and DEM GeoTIFF rasters from LAS/LAZ,
- creating hillshade preview rasters,
- producing machine-readable summary manifests,
- cropping public HRDEM raster products for small working areas.

The project is now structured as a proper Python package with install metadata, console commands, tests, documentation, and example outputs.

## What The Models Mean

`DSM` means Digital Surface Model. It represents the top visible surface in each raster cell: canopy, roofs, terrain, bridges, and other surface objects.

`DTM` means Digital Terrain Model. It represents bare-earth terrain. In this toolkit, the DTM is generated from ground-classified LiDAR points, class `2` by default.

`DEM` means Digital Elevation Model. This term is used differently across organizations. In this toolkit, the DEM output defaults to the DTM because most terrain workflows expect DEM to mean bare-earth elevation. You can choose DSM as the DEM source with `--dem-source dsm`.

## Project Layout

```text
lidar_elevation_project/
  pyproject.toml
  requirements.txt
  README.md
  NOTICE.md
  src/
    lidar_elevation_toolkit/
      __init__.py
      __main__.py
      cli.py
      models.py
      lidarbc.py
      lidarbc_pipeline.py
      hrdem.py
  docs/
    LIDARBC_FERNIE_WORKFLOW.md
    HRDEM_JASPER_WORKFLOW.md
    ROADMAP.md
  tests/
    test_cli_configuration.py
  example_outputs/
    jasper_hrdem/
    lidarbc_fernie/
```

## Installation

Python 3.10 to 3.12 is recommended for the widest GIS package compatibility on Windows. Python 3.14 worked during local validation because compatible wheels were available.

```powershell
cd "C:\path\to\lidar_elevation_project"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .
```

If `rasterio` fails to install through pip, use conda-forge:

```powershell
conda create -n lidar-elevation -c conda-forge python=3.12 laspy lazrs rasterio pyproj numpy pytest
conda activate lidar-elevation
python -m pip install -e .
```

## Console Commands

After installation, these commands are available:

```text
lidar-elevation
  Unified command with subcommands.

lidar-models
  Generate DSM, DTM, DEM, summaries, and hillshades from LAS/LAZ.

lidarbc-query
  Query LiDARBC by WGS84 longitude/latitude.

lidarbc-build
  Query LiDARBC, optionally download the point cloud, then generate models.

hrdem-crop
  Crop public Government of Canada HRDEM DSM/DTM rasters.
```

You can also run the unified command as:

```powershell
python -m lidar_elevation_toolkit --help
```

## Core Workflow: Generate DSM, DTM, DEM From LAS/LAZ

```powershell
lidar-models "C:\path\to\point_cloud.laz" `
  --out-dir ".\outputs\models" `
  --prefix "site_001" `
  --resolution 1 `
  --crs EPSG:26911 `
  --ground-classes 2 `
  --exclude-classes 7,18 `
  --fill-distance 5 `
  --hillshade
```

Outputs:

```text
site_001_dsm.tif
site_001_dtm.tif
site_001_dem.tif
site_001_dsm_hillshade.tif
site_001_dtm_hillshade.tif
site_001_dem_hillshade.tif
site_001_summary.json
```

## New Professional Functionality: Bounds-Based Processing

The model generator now supports a projected source-CRS processing window:

```powershell
lidar-models "C:\path\to\large_tile.laz" `
  --bounds "650000,5480000,651000,5481000" `
  --out-dir ".\outputs\clipped_area" `
  --resolution 1 `
  --crs EPSG:26911 `
  --hillshade
```

Important: `--bounds` uses the coordinate system of the point cloud, not longitude/latitude. For LiDARBC UTM zone 11 data, that is usually metres in EPSG:26911.

## LiDARBC Coordinate Workflow

Use `lidarbc-query` when you know a coordinate and want to find public LiDARBC files.

Example for Fernie, BC:

```powershell
lidarbc-query --lon -115.063 --lat 49.504 --out-dir ".\outputs\lidarbc_fernie"
```

This writes a manifest with matching point cloud, DSM, and DEM records.

To download only the selected point cloud:

```powershell
lidarbc-query --lon -115.063 --lat 49.504 `
  --out-dir ".\outputs\lidarbc_fernie" `
  --download pointcloud
```

The Fernie coordinate used in the included example selected:

```text
Point cloud:
bc_082g055_2_1_2_xyes_8_utm11_2022.laz

DSM:
bc_082g055_xli1m_utm11_2022.tif

DEM:
bc_082g055_xli1m_utm11_2022.tif
```

## LiDARBC Coordinate-To-Model Workflow

Use `lidarbc-build` for an integrated workflow.

Safe manifest-only mode:

```powershell
lidarbc-build --lon -115.063 --lat 49.504 `
  --out-dir ".\outputs\fernie_build" `
  --prefix "fernie_2022" `
  --query-only
```

Download the selected point cloud and generate models:

```powershell
lidarbc-build --lon -115.063 --lat 49.504 `
  --out-dir ".\outputs\fernie_build" `
  --prefix "fernie_2022" `
  --resolution 1 `
  --crs EPSG:26911 `
  --ground-classes 2 `
  --exclude-classes 7,18 `
  --fill-distance 5 `
  --hillshade
```

Add `--download-derived` if you also want LiDARBC's derived DSM and DEM GeoTIFF files. These files can be large, often hundreds of megabytes each.

## HRDEM Raster Crop Workflow

Use `hrdem-crop` for public Government of Canada HRDEM LiDAR-derived raster products.

```powershell
hrdem-crop --bbox "-118.115,52.825,-118.095,52.840" `
  --out-dir ".\outputs\jasper_hrdem" `
  --prefix "jasper_hrdem"
```

The bbox order is:

```text
min_lon,min_lat,max_lon,max_lat
```

This command reads only the requested window from cloud-hosted GeoTIFF sources.

## Working With Different Coordinates

There are three coordinate scenarios.

### 1. LiDARBC Point Lookup

Use WGS84 longitude and latitude:

```powershell
lidarbc-query --lon -123.1207 --lat 49.2827
```

If no records are found:

```text
Check that longitude comes before latitude.
Try a nearby point.
Remove or change --preferred-year.
Open LiDARBC and verify that data exists for the area.
```

### 2. HRDEM Crop By Geographic Bounding Box

Use WGS84 bounding boxes:

```powershell
hrdem-crop --bbox "-118.13,52.82,-118.10,52.845"
```

Keep the crop small. At 1 metre resolution, even modest areas can become millions of pixels.

### 3. LAS/LAZ Processing Bounds

Use projected coordinates in the source point cloud CRS:

```powershell
lidar-models input.laz --bounds "min_x,min_y,max_x,max_y"
```

For LiDARBC `utm11` files, use EPSG:26911 metre coordinates. If you only have longitude/latitude and need projected bounds, convert them first in QGIS, pyproj, or another GIS tool.

## Data Quality Notes

The quality of DTM output depends on ground classification. A reliable DTM requires ground points, normally LAS class `2`.

If the point cloud is unclassified or poorly classified, `--dtm-strategy lowest` can produce a rough approximation:

```powershell
lidar-models input.laz --dtm-strategy lowest
```

Use this carefully. It can be wrong in forest, buildings, water, bridges, crops, and steep terrain.

## Performance Notes

The model generator stores output grids in memory. Large extents at fine resolution require more RAM.

If a run is too large:

```text
Increase --resolution.
Use --bounds to process a smaller area.
Process tiles separately.
Avoid large --fill-distance values.
Use --allow-large-grid only when you are confident the machine has enough memory.
```

## Validation

Recommended checks:

```text
Open outputs in QGIS.
Check CRS and pixel size.
Compare DSM and DTM.
Inspect hillshades.
Review *_summary.json.
Review source accuracy reports when available.
```

## Testing

After installing development dependencies:

```powershell
python -m pytest
```

The included tests are smoke tests for parser behavior and package wiring. Production deployments should add raster regression tests with known small LAS/LAZ fixtures.

## Professional Expansion Roadmap

Recommended next improvements:

```text
Add WGS84 bbox-to-source-CRS conversion for LAS/LAZ clipping.
Add polygon clipping from GeoJSON or shapefile.
Add PDAL-based ground classification and filtering.
Add chunked/tiled raster writing for very large jobs.
Add Cloud Optimized GeoTIFF output.
Add slope, aspect, contours, roughness, and canopy height model outputs.
Add resume and checksum support for large downloads.
Add structured QA reports in HTML/PDF.
Add QGIS project generation.
Add batch jobs from CSV.
Add STAC metadata export for generated outputs.
Add a desktop or web UI for non-command-line users.
```

## Source Data References

LiDARBC:

```text
https://lidar.gov.bc.ca/
https://lidar.gov.bc.ca/pages/download-discovery
https://bcgov03.maps.arcgis.com/home/item.html?id=5f6a1f31212a4cb2826743d2e52ef02a
https://services6.arcgis.com/ubm4tcTYICKBpist/arcgis/rest/services/LiDAR_BC_S3_Public/FeatureServer
https://catalogue.data.gov.bc.ca/dataset/d08b2795-d192-4377-8056-eccef50296e6
https://catalogue.data.gov.bc.ca/dataset/cc11fb58-4837-4d6f-b783-95173e040983
```

Government of Canada HRDEM:

```text
https://open.canada.ca/data/en/dataset/957782bf-847c-4644-a757-e383c0057995
https://datacube.services.geo.ca/stac/api/collections/hrdem-lidar/items/NRCAN-Jasper_Park_2019_2-1m
```

