# Roadmap

The project is functional for real LiDAR workflows, but several additions would make it stronger for operational use.

## Near-Term Improvements

```text
1. Add WGS84 bbox conversion into the source CRS for LAS/LAZ clipping.
2. Add polygon clipping from GeoJSON and shapefile inputs.
3. Add resumable downloads and checksum validation for large LiDARBC files.
4. Add Cloud Optimized GeoTIFF output.
5. Add HTML QA reports with source metadata, raster stats, and preview images.
6. Add more tests with small fixture point clouds.
```

## Processing Improvements

```text
1. Add PDAL integration for robust ground classification.
2. Add tiled/chunked raster writing for very large extents.
3. Add slope, aspect, roughness, contours, and canopy height model outputs.
4. Add DSM-minus-DTM normalized height output.
5. Add mosaicking across generated tiles.
```

## Product Improvements

```text
1. Add a QGIS project writer.
2. Add batch job support from CSV.
3. Add STAC metadata export.
4. Add a desktop or web interface.
5. Add project configuration files for repeatable production runs.
```

## Quality Goals

```text
1. Every generated raster should have source provenance.
2. Every workflow should write a manifest.
3. Every large download should be restartable.
4. Every production run should have enough metadata to reproduce it later.
```

