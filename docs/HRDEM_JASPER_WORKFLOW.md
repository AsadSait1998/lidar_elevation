# HRDEM Jasper Workflow

This workflow uses Government of Canada HRDEM LiDAR-derived DSM and DTM rasters for Jasper National Park.

## Public Sources

```text
Open Canada HRDEM:
https://open.canada.ca/data/en/dataset/957782bf-847c-4644-a757-e383c0057995

Jasper HRDEM STAC item:
https://datacube.services.geo.ca/stac/api/collections/hrdem-lidar/items/NRCAN-Jasper_Park_2019_2-1m
```

## Crop A Small Area

```powershell
hrdem-crop --bbox "-118.115,52.825,-118.095,52.840" `
  --out-dir ".\outputs\jasper_hrdem" `
  --prefix "jasper_hrdem"
```

The bbox order is:

```text
min_lon,min_lat,max_lon,max_lat
```

## Outputs

```text
jasper_hrdem_dsm.tif
jasper_hrdem_dtm.tif
jasper_hrdem_dem.tif
jasper_hrdem_dsm_hillshade.tif
jasper_hrdem_dtm_hillshade.tif
jasper_hrdem_dem_hillshade.tif
jasper_hrdem_summary.json
```

## Notes

The HRDEM workflow starts from already-derived raster products, not raw point clouds. Use it when the public raster product is the best available source. Use `lidar-models` when you have raw LAS/LAZ data and need to generate DSM, DTM, and DEM yourself.

Keep crops small. HRDEM is high resolution, so large geographic extents can produce very large rasters.

