# LiDARBC Fernie Workflow

This workflow uses the official LiDARBC Open LiDAR Data Index to find public point cloud, DSM, and DEM products near Fernie, British Columbia.

## Coordinate

```text
longitude: -115.063
latitude:   49.504
```

## Query Available Products

```powershell
lidarbc-query --lon -115.063 --lat 49.504 `
  --out-dir ".\outputs\lidarbc_fernie" `
  --prefix "lidarbc_fernie"
```

The query writes:

```text
outputs\lidarbc_fernie\lidarbc_fernie_manifest.json
```

## Products Found

```text
Point cloud:
bc_082g055_2_1_2_xyes_8_utm11_2022.laz
Approx size: 339.8 MiB

DSM:
bc_082g055_xli1m_utm11_2022.tif
Approx size: 606.3 MiB

DEM:
bc_082g055_xli1m_utm11_2022.tif
Approx size: 600.7 MiB
```

## Download The Point Cloud

```powershell
lidarbc-query --lon -115.063 --lat 49.504 `
  --out-dir ".\outputs\lidarbc_fernie" `
  --prefix "lidarbc_fernie" `
  --download pointcloud
```

## Generate Models From The Point Cloud

```powershell
lidar-models `
  ".\outputs\lidarbc_fernie\downloads\pointcloud\bc_082g055_2_1_2_xyes_8_utm11_2022.laz" `
  --out-dir ".\outputs\lidarbc_fernie\models" `
  --prefix "fernie_2022" `
  --resolution 1 `
  --crs EPSG:26911 `
  --ground-classes 2 `
  --exclude-classes 7,18 `
  --fill-distance 5 `
  --hillshade
```

## Integrated Build

Use this when you want the query, download, and model generation in one workflow:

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

## Processing A Smaller Area

If the downloaded tile is too large for the intended analysis, use projected bounds:

```powershell
lidar-models ".\path\to\fernie_tile.laz" `
  --bounds "min_x,min_y,max_x,max_y" `
  --out-dir ".\outputs\fernie_subset" `
  --resolution 1 `
  --crs EPSG:26911 `
  --hillshade
```

Convert longitude/latitude coordinates to EPSG:26911 before using `--bounds`.

