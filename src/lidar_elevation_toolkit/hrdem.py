#!/usr/bin/env python3
"""Create a small Jasper, Alberta HRDEM LiDAR-derived raster crop.

This script uses the federal CanElevation HRDEM STAC API. The source data are
already LiDAR-derived DSM/DTM Cloud Optimized GeoTIFFs, so this workflow is
useful when raw LAS/LAZ point clouds are not available.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


STAC_SEARCH_URL = "https://datacube.services.geo.ca/stac/api/search"
COLLECTION = "hrdem-lidar"

# Small default window in Jasper National Park near Jasper townsite / The Whistlers.
# Change this if you have exact Fernie/Fiddle/Fernie Hills coordinates.
DEFAULT_BBOX = "-118.115,52.825,-118.095,52.840"
DEFAULT_PREFIX = "jasper_hrdem"
DEFAULT_NODATA = -9999.0


def load_dependencies() -> tuple[Any, Any, Any, Any]:
    missing: list[str] = []
    try:
        import numpy as np
    except ImportError:
        np = None
        missing.append("numpy")

    try:
        import rasterio
        from rasterio.warp import transform_bounds
        from rasterio.windows import Window, from_bounds, intersection, transform as window_transform
    except ImportError:
        rasterio = None
        transform_bounds = None
        Window = None
        from_bounds = None
        intersection = None
        window_transform = None
        missing.append("rasterio")

    if missing:
        requirements = Path(__file__).resolve().with_name("requirements.txt")
        raise SystemExit(
            "Missing required Python packages: "
            f"{', '.join(sorted(set(missing)))}\n\n"
            "Install them with:\n"
            f"  python -m pip install -r \"{requirements}\"\n"
        )

    return np, rasterio, transform_bounds, {
        "Window": Window,
        "from_bounds": from_bounds,
        "intersection": intersection,
        "window_transform": window_transform,
    }


def parse_bbox(raw: str) -> tuple[float, float, float, float]:
    try:
        values = tuple(float(part.strip()) for part in raw.split(","))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Use bbox as min_lon,min_lat,max_lon,max_lat.") from exc

    if len(values) != 4:
        raise argparse.ArgumentTypeError("Use bbox as min_lon,min_lat,max_lon,max_lat.")

    min_lon, min_lat, max_lon, max_lat = values
    if min_lon >= max_lon or min_lat >= max_lat:
        raise argparse.ArgumentTypeError("Bbox min values must be less than max values.")
    if not (-180 <= min_lon <= 180 and -180 <= max_lon <= 180):
        raise argparse.ArgumentTypeError("Longitude values must be between -180 and 180.")
    if not (-90 <= min_lat <= 90 and -90 <= max_lat <= 90):
        raise argparse.ArgumentTypeError("Latitude values must be between -90 and 90.")
    return values


def fetch_json(url: str) -> dict[str, Any]:
    request = urllib.request.Request(url, headers={"User-Agent": "lidar-elevation-toolkit/1.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def search_hrdem_item(bbox: tuple[float, float, float, float]) -> dict[str, Any]:
    params = urllib.parse.urlencode(
        {
            "collections": COLLECTION,
            "bbox": ",".join(str(value) for value in bbox),
            "limit": 10,
        }
    )
    data = fetch_json(f"{STAC_SEARCH_URL}?{params}")
    features = data.get("features", [])
    if not features:
        raise SystemExit(
            "No HRDEM LiDAR-derived dataset intersects that bbox. "
            "Try a larger or different Jasper-area bbox."
        )

    for feature in features:
        assets = feature.get("assets", {})
        if "dsm" in assets and "dtm" in assets:
            return feature

    raise SystemExit("Found HRDEM features, but none had both DSM and DTM assets.")


def clamp_window(window_tools: dict[str, Any], window: Any, width: int, height: int) -> Any:
    full = window_tools["Window"](0, 0, width, height)
    try:
        return window_tools["intersection"](window, full)
    except Exception as exc:
        raise SystemExit("Requested bbox does not overlap the raster grid.") from exc


def crop_cog(
    np: Any,
    rasterio: Any,
    transform_bounds: Any,
    window_tools: dict[str, Any],
    url: str,
    out_path: Path,
    bbox_wgs84: tuple[float, float, float, float],
    max_pixels: int,
    nodata: float,
) -> dict[str, Any]:
    with rasterio.Env(
        GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
        CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.TIF",
    ):
        with rasterio.open(url) as src:
            if src.crs is None:
                raise SystemExit(f"Source raster has no CRS: {url}")

            projected_bbox = transform_bounds("EPSG:4326", src.crs, *bbox_wgs84, densify_pts=21)
            window = window_tools["from_bounds"](*projected_bbox, transform=src.transform)
            window = window.round_offsets().round_lengths()
            window = clamp_window(window_tools, window, src.width, src.height)

            pixels = int(window.width * window.height)
            if pixels <= 0:
                raise SystemExit("Requested bbox produced an empty raster crop.")
            if pixels > max_pixels:
                raise SystemExit(
                    f"Requested crop has {pixels:,} pixels, above --max-pixels={max_pixels:,}. "
                    "Use a smaller bbox or raise --max-pixels."
                )

            data = src.read(1, window=window, masked=True)
            mask = np.ma.getmaskarray(data)
            source_nodata = src.nodata if src.nodata is not None else nodata
            out_transform = window_tools["window_transform"](window, src.transform)
            profile = src.profile.copy()
            profile.update(
                driver="GTiff",
                height=data.shape[0],
                width=data.shape[1],
                transform=out_transform,
                nodata=source_nodata,
                compress="deflate",
                predictor=3,
                bigtiff="IF_SAFER",
            )

            out_path.parent.mkdir(parents=True, exist_ok=True)
            with rasterio.open(out_path, "w", **profile) as dst:
                dst.write(data.filled(source_nodata), 1)
                dst.write_mask((~mask).astype("uint8") * 255)
                dst.update_tags(
                    source_url=url,
                    source_collection=COLLECTION,
                    crop_bbox_wgs84=",".join(str(value) for value in bbox_wgs84),
                )

            valid = ~mask
            valid_count = int(valid.sum())
            if valid_count:
                values = data.compressed()
                min_value = float(values.min())
                max_value = float(values.max())
                mean_value = float(values.mean())
            else:
                min_value = max_value = mean_value = None

            return {
                "path": str(out_path),
                "source_url": url,
                "crs": str(src.crs),
                "width": int(data.shape[1]),
                "height": int(data.shape[0]),
                "valid_pixels": valid_count,
                "min": min_value,
                "max": max_value,
                "mean": mean_value,
                "pixel_size_x": float(abs(out_transform.a)),
                "pixel_size_y": float(abs(out_transform.e)),
            }


def make_hillshade(np: Any, data: Any, resolution_x: float, resolution_y: float) -> Any:
    mask = np.ma.getmaskarray(data)
    if int((~mask).sum()) > 0:
        fill_value = float(np.ma.median(data))
    else:
        fill_value = 0.0
    work = data.filled(fill_value).astype("float32")

    grad_y, grad_x = np.gradient(work, resolution_y, resolution_x)
    slope = np.arctan(np.sqrt(grad_x * grad_x + grad_y * grad_y))
    aspect = np.arctan2(-grad_x, grad_y)
    azimuth_rad = np.deg2rad(360.0 - 315.0 + 90.0)
    altitude_rad = np.deg2rad(45.0)
    shaded = (
        np.sin(altitude_rad) * np.cos(slope)
        + np.cos(altitude_rad) * np.sin(slope) * np.cos(azimuth_rad - aspect)
    )
    hillshade = (np.clip(shaded, 0.0, 1.0) * 255.0).astype("uint8")
    hillshade[mask] = 0
    return hillshade


def write_hillshade(np: Any, rasterio: Any, source_path: Path, out_path: Path) -> dict[str, Any]:
    with rasterio.open(source_path) as src:
        data = src.read(1, masked=True)
        hillshade = make_hillshade(np, data, abs(src.transform.a), abs(src.transform.e))
        profile = src.profile.copy()
        profile.pop("predictor", None)
        profile.update(dtype="uint8", nodata=0, compress="deflate")
        with rasterio.open(out_path, "w", **profile) as dst:
            dst.write(hillshade, 1)
            dst.write_mask((hillshade > 0).astype("uint8") * 255)
            dst.update_tags(source_raster=str(source_path), model="hillshade")

    return {"path": str(out_path), "source_raster": str(source_path)}


def copy_dem_from_dtm(dtm_path: Path, dem_path: Path) -> dict[str, str]:
    shutil.copyfile(dtm_path, dem_path)
    return {"path": str(dem_path), "source_raster": str(dtm_path), "model": "DEM from DTM"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Crop public LiDAR-derived HRDEM DSM/DTM data for a Jasper-area workflow.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--bbox",
        type=parse_bbox,
        default=parse_bbox(DEFAULT_BBOX),
        help="WGS84 crop bbox as min_lon,min_lat,max_lon,max_lat.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("hrdem_outputs/jasper"),
        help="Output folder.",
    )
    parser.add_argument("--prefix", default=DEFAULT_PREFIX, help="Output filename prefix.")
    parser.add_argument(
        "--max-pixels",
        type=int,
        default=5_000_000,
        help="Safety limit for each cropped raster.",
    )
    parser.add_argument("--nodata", type=float, default=DEFAULT_NODATA, help="Fallback NoData value.")
    parser.add_argument("--skip-hillshade", action="store_true", help="Do not write hillshade previews.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.max_pixels <= 0:
        raise SystemExit("--max-pixels must be greater than zero.")

    np, rasterio, transform_bounds, window_tools = load_dependencies()
    item = search_hrdem_item(args.bbox)
    assets = item["assets"]
    args.out_dir.mkdir(parents=True, exist_ok=True)

    print(f"Using HRDEM item: {item['id']}", file=sys.stderr)
    print(f"DSM source: {assets['dsm']['href']}", file=sys.stderr)
    print(f"DTM source: {assets['dtm']['href']}", file=sys.stderr)

    outputs: dict[str, Any] = {
        "source": {
            "stac_item_id": item["id"],
            "collection": item["collection"],
            "stac_item_url": next(
                (link["href"] for link in item.get("links", []) if link.get("rel") == "self"),
                None,
            ),
            "bbox_wgs84": list(args.bbox),
            "dsm_url": assets["dsm"]["href"],
            "dtm_url": assets["dtm"]["href"],
        }
    }

    dsm_path = args.out_dir / f"{args.prefix}_dsm.tif"
    dtm_path = args.out_dir / f"{args.prefix}_dtm.tif"
    dem_path = args.out_dir / f"{args.prefix}_dem.tif"

    outputs["DSM"] = crop_cog(
        np,
        rasterio,
        transform_bounds,
        window_tools,
        assets["dsm"]["href"],
        dsm_path,
        args.bbox,
        args.max_pixels,
        args.nodata,
    )
    outputs["DTM"] = crop_cog(
        np,
        rasterio,
        transform_bounds,
        window_tools,
        assets["dtm"]["href"],
        dtm_path,
        args.bbox,
        args.max_pixels,
        args.nodata,
    )
    outputs["DEM"] = copy_dem_from_dtm(dtm_path, dem_path)

    if not args.skip_hillshade:
        outputs["DSM_HILLSHADE"] = write_hillshade(
            np, rasterio, dsm_path, args.out_dir / f"{args.prefix}_dsm_hillshade.tif"
        )
        outputs["DTM_HILLSHADE"] = write_hillshade(
            np, rasterio, dtm_path, args.out_dir / f"{args.prefix}_dtm_hillshade.tif"
        )
        outputs["DEM_HILLSHADE"] = write_hillshade(
            np, rasterio, dem_path, args.out_dir / f"{args.prefix}_dem_hillshade.tif"
        )

    summary_path = args.out_dir / f"{args.prefix}_summary.json"
    summary_path.write_text(json.dumps(outputs, indent=2), encoding="utf-8")
    outputs["SUMMARY"] = {"path": str(summary_path)}

    print("\nCreated outputs:")
    for name, info in outputs.items():
        if isinstance(info, dict) and "path" in info:
            print(f"  {name}: {info['path']}")
    print(f"  SUMMARY: {summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
