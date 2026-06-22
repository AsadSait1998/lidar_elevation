#!/usr/bin/env python3
"""Generate DSM, DTM, and DEM GeoTIFF rasters from LAS/LAZ LiDAR points."""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DEFAULT_NODATA = -9999.0


@dataclass(frozen=True)
class Dependencies:
    np: Any
    laspy: Any
    rasterio: Any
    from_origin: Any
    fillnodata: Any


@dataclass(frozen=True)
class Bounds:
    min_x: float
    min_y: float
    max_x: float
    max_y: float


@dataclass
class RasterStats:
    valid_cells: int
    min: float | None
    max: float | None
    mean: float | None


@dataclass
class Options:
    inputs: list[Path]
    out_dir: Path
    prefix: str
    resolution: float
    crs: str | None
    clip_bounds: Bounds | None
    dtm_strategy: str
    ground_classes: set[int]
    ground_aggregation: str
    exclude_classes: set[int]
    dem_source: str
    fill_distance: float
    fill_smoothing: int
    chunk_size: int
    max_cells: int
    allow_large_grid: bool
    hillshade: bool
    overwrite: bool
    nodata: float


def load_dependencies() -> Dependencies:
    missing: list[str] = []

    try:
        import numpy as np
    except ImportError:
        missing.append("numpy")
        np = None

    try:
        import laspy
    except ImportError:
        missing.append("laspy")
        laspy = None

    try:
        import rasterio
        from rasterio.fill import fillnodata
        from rasterio.transform import from_origin
    except ImportError:
        missing.append("rasterio")
        rasterio = None
        fillnodata = None
        from_origin = None

    if missing:
        requirements = Path(__file__).resolve().with_name("requirements.txt")
        packages = ", ".join(sorted(set(missing)))
        raise SystemExit(
            "Missing required Python packages: "
            f"{packages}\n\nInstall them with:\n"
            f"  python -m pip install -r \"{requirements}\"\n\n"
            "For Windows GIS wheels, Python 3.10-3.12 is usually the easiest path."
        )

    return Dependencies(
        np=np,
        laspy=laspy,
        rasterio=rasterio,
        from_origin=from_origin,
        fillnodata=fillnodata,
    )


def parse_class_set(raw: str) -> set[int]:
    raw = raw.strip()
    if not raw:
        return set()

    classes: set[int] = set()
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        try:
            value = int(item)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(
                f"Invalid class value '{item}'. Use comma-separated integers."
            ) from exc
        if value < 0 or value > 255:
            raise argparse.ArgumentTypeError("LAS classes must be between 0 and 255.")
        classes.add(value)
    return classes


def warn(message: str) -> None:
    print(f"Warning: {message}", file=sys.stderr)


def collect_bounds_and_crs(deps: Dependencies, inputs: list[Path]) -> tuple[Bounds, str | None]:
    min_x = math.inf
    min_y = math.inf
    max_x = -math.inf
    max_y = -math.inf
    detected_crs: str | None = None

    for path in inputs:
        with deps.laspy.open(path) as reader:
            header = reader.header
            min_x = min(min_x, float(header.mins[0]))
            min_y = min(min_y, float(header.mins[1]))
            max_x = max(max_x, float(header.maxs[0]))
            max_y = max(max_y, float(header.maxs[1]))

            if detected_crs is None:
                try:
                    parsed = header.parse_crs()
                except Exception:
                    parsed = None
                if parsed is not None:
                    if hasattr(parsed, "to_wkt"):
                        detected_crs = parsed.to_wkt()
                    else:
                        detected_crs = str(parsed)

    if not math.isfinite(min_x) or not math.isfinite(max_x):
        raise SystemExit("Could not read bounds from the input LAS/LAZ file(s).")
    if min_x >= max_x or min_y >= max_y:
        raise SystemExit("Input LAS/LAZ bounds are empty or invalid.")

    return Bounds(min_x=min_x, min_y=min_y, max_x=max_x, max_y=max_y), detected_crs


def grid_shape(bounds: Bounds, resolution: float) -> tuple[int, int]:
    width = int(math.ceil((bounds.max_x - bounds.min_x) / resolution))
    height = int(math.ceil((bounds.max_y - bounds.min_y) / resolution))
    if width <= 0 or height <= 0:
        raise SystemExit("Computed raster grid is empty. Check --resolution and input bounds.")
    return height, width


def intersect_bounds(input_bounds: Bounds, clip_bounds: Bounds | None) -> Bounds:
    if clip_bounds is None:
        return input_bounds

    clipped = Bounds(
        min_x=max(input_bounds.min_x, clip_bounds.min_x),
        min_y=max(input_bounds.min_y, clip_bounds.min_y),
        max_x=min(input_bounds.max_x, clip_bounds.max_x),
        max_y=min(input_bounds.max_y, clip_bounds.max_y),
    )
    if clipped.min_x >= clipped.max_x or clipped.min_y >= clipped.max_y:
        raise SystemExit("The requested --bounds area does not overlap the input point cloud.")
    return clipped


def check_grid_size(height: int, width: int, options: Options) -> None:
    cells = height * width
    if cells <= options.max_cells or options.allow_large_grid:
        return

    raise SystemExit(
        f"Grid would contain {cells:,} cells ({width:,} x {height:,}), which is above "
        f"--max-cells={options.max_cells:,}.\n"
        "Use a larger --resolution, clip the input first, or rerun with --allow-large-grid "
        "if you have enough RAM."
    )


def empty_float_grid(np: Any, shape: tuple[int, int], fill: float) -> Any:
    grid = np.empty(shape, dtype=np.float32)
    grid.fill(fill)
    return grid


def empty_uint_grid(np: Any, shape: tuple[int, int]) -> Any:
    return np.zeros(shape, dtype=np.uint32)


def allocate_grids(deps: Dependencies, shape: tuple[int, int], options: Options) -> dict[str, Any]:
    np = deps.np
    grids: dict[str, Any] = {
        "dsm": empty_float_grid(np, shape, -np.inf),
    }

    needs_lowest = options.dtm_strategy in {"auto", "lowest"}
    if needs_lowest:
        grids["lowest"] = empty_float_grid(np, shape, np.inf)

    if options.dtm_strategy in {"auto", "classified"}:
        if options.ground_aggregation == "mean":
            grids["ground_sum"] = np.zeros(shape, dtype=np.float64)
            grids["ground_count"] = empty_uint_grid(np, shape)
        elif options.ground_aggregation == "min":
            grids["ground_min"] = empty_float_grid(np, shape, np.inf)
        elif options.ground_aggregation == "max":
            grids["ground_max"] = empty_float_grid(np, shape, -np.inf)

    return grids


def points_to_rows_cols(
    np: Any,
    x: Any,
    y: Any,
    bounds: Bounds,
    resolution: float,
    height: int,
    width: int,
) -> tuple[Any, Any, Any]:
    cols = np.floor((x - bounds.min_x) / resolution).astype(np.int64)
    rows = np.floor((bounds.max_y - y) / resolution).astype(np.int64)

    valid = (
        (x >= bounds.min_x)
        & (x <= bounds.max_x)
        & (y >= bounds.min_y)
        & (y <= bounds.max_y)
    )
    rows = np.clip(rows, 0, height - 1)
    cols = np.clip(cols, 0, width - 1)

    return rows[valid], cols[valid], valid


def class_mask(np: Any, classifications: Any, include: set[int] | None, exclude: set[int]) -> Any:
    mask = np.ones(classifications.shape, dtype=bool)
    if include is not None:
        mask &= np.isin(classifications, list(include))
    if exclude:
        mask &= ~np.isin(classifications, list(exclude))
    return mask


def stream_lidar_to_grids(
    deps: Dependencies,
    bounds: Bounds,
    shape: tuple[int, int],
    options: Options,
) -> dict[str, Any]:
    np = deps.np
    height, width = shape
    grids = allocate_grids(deps, shape, options)
    total_points = 0
    dsm_points = 0
    ground_points = 0

    for path in options.inputs:
        print(f"Reading {path}", file=sys.stderr)
        with deps.laspy.open(path) as reader:
            for points in reader.chunk_iterator(options.chunk_size):
                x = np.asarray(points.x)
                y = np.asarray(points.y)
                z = np.asarray(points.z, dtype=np.float32)
                classifications = np.asarray(points.classification, dtype=np.uint8)

                total_points += int(z.size)
                rows, cols, in_bounds = points_to_rows_cols(
                    np=np,
                    x=x,
                    y=y,
                    bounds=bounds,
                    resolution=options.resolution,
                    height=height,
                    width=width,
                )
                if rows.size == 0:
                    continue

                z_in = z[in_bounds]
                classes_in = classifications[in_bounds]

                surface_mask = class_mask(
                    np=np,
                    classifications=classes_in,
                    include=None,
                    exclude=options.exclude_classes,
                )
                if surface_mask.any():
                    dsm_points += int(surface_mask.sum())
                    np.maximum.at(
                        grids["dsm"],
                        (rows[surface_mask], cols[surface_mask]),
                        z_in[surface_mask],
                    )

                    if "lowest" in grids:
                        np.minimum.at(
                            grids["lowest"],
                            (rows[surface_mask], cols[surface_mask]),
                            z_in[surface_mask],
                        )

                if options.dtm_strategy in {"auto", "classified"}:
                    ground_mask = class_mask(
                        np=np,
                        classifications=classes_in,
                        include=options.ground_classes,
                        exclude=options.exclude_classes,
                    )
                    if ground_mask.any():
                        ground_points += int(ground_mask.sum())
                        ground_rows = rows[ground_mask]
                        ground_cols = cols[ground_mask]
                        ground_z = z_in[ground_mask]

                        if options.ground_aggregation == "mean":
                            np.add.at(grids["ground_sum"], (ground_rows, ground_cols), ground_z)
                            np.add.at(grids["ground_count"], (ground_rows, ground_cols), 1)
                        elif options.ground_aggregation == "min":
                            np.minimum.at(grids["ground_min"], (ground_rows, ground_cols), ground_z)
                        elif options.ground_aggregation == "max":
                            np.maximum.at(grids["ground_max"], (ground_rows, ground_cols), ground_z)

    grids["total_points"] = total_points
    grids["dsm_points"] = dsm_points
    grids["ground_points"] = ground_points
    return grids


def build_dtm(deps: Dependencies, grids: dict[str, Any], options: Options) -> tuple[Any, Any, str]:
    np = deps.np

    if options.dtm_strategy == "lowest":
        dtm = grids["lowest"].copy()
        valid = np.isfinite(dtm)
        return dtm, valid, "lowest non-noise point per cell"

    ground_points = int(grids["ground_points"])
    if options.dtm_strategy == "auto" and ground_points == 0:
        warn(
            "No ground-classified points were found. DTM is using the lowest non-noise "
            "point per cell, which is an approximation."
        )
        dtm = grids["lowest"].copy()
        valid = np.isfinite(dtm)
        return dtm, valid, "auto fallback: lowest non-noise point per cell"

    if options.ground_aggregation == "mean":
        count = grids["ground_count"]
        valid = count > 0
        dtm = empty_float_grid(np, count.shape, np.nan)
        dtm[valid] = (grids["ground_sum"][valid] / count[valid]).astype(np.float32)
        return dtm, valid, "mean of ground-classified points"

    if options.ground_aggregation == "min":
        dtm = grids["ground_min"].copy()
        valid = np.isfinite(dtm)
        return dtm, valid, "minimum ground-classified point per cell"

    dtm = grids["ground_max"].copy()
    valid = np.isfinite(dtm)
    return dtm, valid, "maximum ground-classified point per cell"


def fill_missing_cells(
    deps: Dependencies,
    data: Any,
    valid: Any,
    options: Options,
) -> tuple[Any, Any]:
    np = deps.np

    if options.fill_distance <= 0:
        out = data.astype(np.float32, copy=True)
        return out, valid.copy()

    if not bool(valid.any()):
        return data.astype(np.float32, copy=True), valid.copy()

    max_search_pixels = max(1, int(math.ceil(options.fill_distance / options.resolution)))
    image = data.astype(np.float32, copy=True)
    image[~valid] = options.nodata

    filled = deps.fillnodata(
        image,
        mask=valid.astype("uint8"),
        max_search_distance=max_search_pixels,
        smoothing_iterations=options.fill_smoothing,
    ).astype(np.float32)
    filled_valid = np.isfinite(filled) & (filled != options.nodata)
    filled[~filled_valid] = options.nodata
    return filled, filled_valid


def stats_for(np: Any, data: Any, valid: Any) -> RasterStats:
    valid_count = int(valid.sum())
    if valid_count == 0:
        return RasterStats(valid_cells=0, min=None, max=None, mean=None)
    values = data[valid]
    return RasterStats(
        valid_cells=valid_count,
        min=float(values.min()),
        max=float(values.max()),
        mean=float(values.mean()),
    )


def ensure_can_write(path: Path, overwrite: bool) -> None:
    if path.exists() and not overwrite:
        raise SystemExit(f"Refusing to overwrite existing file: {path}\nUse --overwrite to replace it.")


def write_geotiff(
    deps: Dependencies,
    path: Path,
    data: Any,
    valid: Any,
    bounds: Bounds,
    options: Options,
    crs: str | None,
    tags: dict[str, str],
) -> None:
    np = deps.np
    ensure_can_write(path, options.overwrite)
    transform = deps.from_origin(bounds.min_x, bounds.max_y, options.resolution, options.resolution)

    raster = data.astype(np.float32, copy=True)
    raster[~valid] = options.nodata

    with deps.rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=raster.shape[0],
        width=raster.shape[1],
        count=1,
        dtype="float32",
        crs=crs,
        transform=transform,
        nodata=options.nodata,
        compress="deflate",
        predictor=3,
        bigtiff="IF_SAFER",
    ) as dataset:
        dataset.write(raster, 1)
        dataset.update_tags(**tags)


def make_hillshade(np: Any, data: Any, valid: Any, resolution: float) -> Any:
    work = data.astype(np.float32, copy=True)
    if bool(valid.any()):
        fill_value = float(np.median(work[valid]))
    else:
        fill_value = 0.0
    work[~valid] = fill_value

    grad_y, grad_x = np.gradient(work, resolution, resolution)
    slope = np.arctan(np.sqrt(grad_x * grad_x + grad_y * grad_y))
    aspect = np.arctan2(-grad_x, grad_y)

    azimuth_rad = np.deg2rad(360.0 - 315.0 + 90.0)
    altitude_rad = np.deg2rad(45.0)
    shaded = (
        np.sin(altitude_rad) * np.cos(slope)
        + np.cos(altitude_rad) * np.sin(slope) * np.cos(azimuth_rad - aspect)
    )
    hillshade = np.clip(shaded, 0.0, 1.0) * 255.0
    hillshade[~valid] = 0
    return hillshade.astype(np.uint8)


def write_hillshade(
    deps: Dependencies,
    path: Path,
    hillshade: Any,
    bounds: Bounds,
    options: Options,
    crs: str | None,
    tags: dict[str, str],
) -> None:
    ensure_can_write(path, options.overwrite)
    transform = deps.from_origin(bounds.min_x, bounds.max_y, options.resolution, options.resolution)

    with deps.rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=hillshade.shape[0],
        width=hillshade.shape[1],
        count=1,
        dtype="uint8",
        crs=crs,
        transform=transform,
        nodata=0,
        compress="deflate",
        bigtiff="IF_SAFER",
    ) as dataset:
        dataset.write(hillshade, 1)
        dataset.update_tags(**tags)


def make_summary(
    np: Any,
    options: Options,
    bounds: Bounds,
    shape: tuple[int, int],
    crs: str | None,
    grids: dict[str, Any],
    rasters: dict[str, tuple[Any, Any]],
    outputs: dict[str, str],
    dtm_method: str,
) -> dict[str, Any]:
    return {
        "inputs": [str(path) for path in options.inputs],
        "bounds": {
            "min_x": bounds.min_x,
            "min_y": bounds.min_y,
            "max_x": bounds.max_x,
            "max_y": bounds.max_y,
        },
        "resolution": options.resolution,
        "clip_bounds": None
        if options.clip_bounds is None
        else {
            "min_x": options.clip_bounds.min_x,
            "min_y": options.clip_bounds.min_y,
            "max_x": options.clip_bounds.max_x,
            "max_y": options.clip_bounds.max_y,
        },
        "width": shape[1],
        "height": shape[0],
        "crs": crs,
        "dtm_method": dtm_method,
        "dem_source": options.dem_source.upper(),
        "total_points": int(grids["total_points"]),
        "dsm_points_used": int(grids["dsm_points"]),
        "ground_points_used": int(grids["ground_points"]),
        "ground_classes": sorted(options.ground_classes),
        "excluded_classes": sorted(options.exclude_classes),
        "fill_distance": options.fill_distance,
        "rasters": {
            name: stats_for(np, data, valid).__dict__
            for name, (data, valid) in rasters.items()
        },
        "outputs": outputs,
    }


def run(options: Options) -> dict[str, str]:
    deps = load_dependencies()
    source_bounds, detected_crs = collect_bounds_and_crs(deps, options.inputs)
    bounds = intersect_bounds(source_bounds, options.clip_bounds)
    crs = options.crs or detected_crs
    if crs is None:
        warn("No CRS was found in the LAS/LAZ header. Use --crs EPSG:XXXX for georeferenced output.")

    shape = grid_shape(bounds, options.resolution)
    check_grid_size(shape[0], shape[1], options)
    options.out_dir.mkdir(parents=True, exist_ok=True)

    print(
        f"Raster grid: {shape[1]:,} columns x {shape[0]:,} rows at {options.resolution:g} map units",
        file=sys.stderr,
    )

    grids = stream_lidar_to_grids(deps=deps, bounds=bounds, shape=shape, options=options)
    np = deps.np

    dsm = grids["dsm"].copy()
    dsm_valid = np.isfinite(dsm)
    dsm, dsm_valid = fill_missing_cells(deps, dsm, dsm_valid, options)

    dtm, dtm_valid, dtm_method = build_dtm(deps, grids, options)
    dtm, dtm_valid = fill_missing_cells(deps, dtm, dtm_valid, options)

    if options.dem_source == "dtm":
        dem = dtm.copy()
        dem_valid = dtm_valid.copy()
    else:
        dem = dsm.copy()
        dem_valid = dsm_valid.copy()

    base_tags = {
        "source": "lidar_elevation_tool",
        "resolution": str(options.resolution),
    }

    outputs: dict[str, str] = {}
    rasters = {
        "DSM": (dsm, dsm_valid),
        "DTM": (dtm, dtm_valid),
        "DEM": (dem, dem_valid),
    }

    for model_name, (data, valid) in rasters.items():
        model_lower = model_name.lower()
        out_path = options.out_dir / f"{options.prefix}_{model_lower}.tif"
        tags = dict(base_tags)
        tags["model"] = model_name
        if model_name == "DTM":
            tags["method"] = dtm_method
        if model_name == "DEM":
            tags["source_model"] = options.dem_source.upper()

        write_geotiff(
            deps=deps,
            path=out_path,
            data=data,
            valid=valid,
            bounds=bounds,
            options=options,
            crs=crs,
            tags=tags,
        )
        outputs[model_name] = str(out_path)

        if options.hillshade:
            shade = make_hillshade(np, data, valid, options.resolution)
            shade_path = options.out_dir / f"{options.prefix}_{model_lower}_hillshade.tif"
            shade_tags = dict(tags)
            shade_tags["model"] = f"{model_name} hillshade"
            write_hillshade(
                deps=deps,
                path=shade_path,
                hillshade=shade,
                bounds=bounds,
                options=options,
                crs=crs,
                tags=shade_tags,
            )
            outputs[f"{model_name}_HILLSHADE"] = str(shade_path)

    summary = make_summary(
        np=np,
        options=options,
        bounds=bounds,
        shape=shape,
        crs=crs,
        grids=grids,
        rasters=rasters,
        outputs=outputs,
        dtm_method=dtm_method,
    )
    summary_path = options.out_dir / f"{options.prefix}_summary.json"
    ensure_can_write(summary_path, options.overwrite)
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    outputs["SUMMARY"] = str(summary_path)
    return outputs


def existing_input(path: str) -> Path:
    candidate = Path(path)
    if not candidate.exists():
        raise argparse.ArgumentTypeError(f"Input file does not exist: {path}")
    if candidate.suffix.lower() not in {".las", ".laz"}:
        raise argparse.ArgumentTypeError("Inputs must be .las or .laz files.")
    return candidate


def positive_float(raw: str) -> float:
    value = float(raw)
    if value <= 0:
        raise argparse.ArgumentTypeError("Value must be greater than zero.")
    return value


def nonnegative_float(raw: str) -> float:
    value = float(raw)
    if value < 0:
        raise argparse.ArgumentTypeError("Value cannot be negative.")
    return value


def parse_bounds(raw: str) -> Bounds:
    try:
        values = [float(part.strip()) for part in raw.split(",")]
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "Use bounds as min_x,min_y,max_x,max_y in the point cloud CRS."
        ) from exc

    if len(values) != 4:
        raise argparse.ArgumentTypeError(
            "Use bounds as min_x,min_y,max_x,max_y in the point cloud CRS."
        )

    min_x, min_y, max_x, max_y = values
    if min_x >= max_x or min_y >= max_y:
        raise argparse.ArgumentTypeError("Bounds min values must be less than max values.")
    return Bounds(min_x=min_x, min_y=min_y, max_x=max_x, max_y=max_y)


def positive_int(raw: str) -> int:
    value = int(raw)
    if value <= 0:
        raise argparse.ArgumentTypeError("Value must be greater than zero.")
    return value


def nonnegative_int(raw: str) -> int:
    value = int(raw)
    if value < 0:
        raise argparse.ArgumentTypeError("Value cannot be negative.")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate DSM, DTM, and DEM GeoTIFF rasters from LAS/LAZ LiDAR point clouds.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("inputs", nargs="+", type=existing_input, help="Input LAS/LAZ file(s).")
    parser.add_argument("-o", "--out-dir", type=Path, default=Path("lidar_outputs"), help="Output folder.")
    parser.add_argument("--prefix", help="Output filename prefix. Defaults to the input stem or lidar_model.")
    parser.add_argument(
        "-r",
        "--resolution",
        type=positive_float,
        default=1.0,
        help="Raster cell size in the same horizontal units as the point cloud.",
    )
    parser.add_argument("--crs", help="Override output CRS, for example EPSG:26912.")
    parser.add_argument(
        "--bounds",
        type=parse_bounds,
        help=(
            "Optional processing bounds as min_x,min_y,max_x,max_y in the point cloud CRS. "
            "Use this to process a smaller area from a larger LAS/LAZ tile."
        ),
    )
    parser.add_argument(
        "--dtm-strategy",
        choices=["auto", "classified", "lowest"],
        default="auto",
        help=(
            "DTM source. auto uses ground-classified points and falls back to lowest "
            "non-noise points only if no ground points exist."
        ),
    )
    parser.add_argument(
        "--ground-classes",
        type=parse_class_set,
        default=parse_class_set("2"),
        help="Comma-separated LAS classes to treat as ground for DTM generation.",
    )
    parser.add_argument(
        "--ground-aggregation",
        choices=["mean", "min", "max"],
        default="mean",
        help="How to combine multiple ground points in one DTM cell.",
    )
    parser.add_argument(
        "--exclude-classes",
        type=parse_class_set,
        default=parse_class_set("7,18"),
        help="Comma-separated LAS classes excluded from DSM and lowest-point DTM calculations.",
    )
    parser.add_argument(
        "--dem-source",
        choices=["dtm", "dsm"],
        default="dtm",
        help="Which generated model to copy as the DEM output.",
    )
    parser.add_argument(
        "--fill-distance",
        type=nonnegative_float,
        default=0.0,
        help="Maximum gap-fill distance in map units. Use 0 to leave empty cells as NoData.",
    )
    parser.add_argument(
        "--fill-smoothing",
        type=nonnegative_int,
        default=0,
        help="GDAL fillnodata smoothing iterations after interpolation.",
    )
    parser.add_argument(
        "--chunk-size",
        type=positive_int,
        default=2_000_000,
        help="Number of points to read from each LAS/LAZ file at a time.",
    )
    parser.add_argument(
        "--max-cells",
        type=positive_int,
        default=30_000_000,
        help="Safety limit for raster grid cells before requiring --allow-large-grid.",
    )
    parser.add_argument(
        "--allow-large-grid",
        action="store_true",
        help="Allow rasters larger than --max-cells. Make sure you have enough RAM.",
    )
    parser.add_argument("--hillshade", action="store_true", help="Also write hillshade GeoTIFF previews.")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing output files.")
    parser.add_argument("--nodata", type=float, default=DEFAULT_NODATA, help="NoData value for output rasters.")
    return parser


def options_from_args(args: argparse.Namespace) -> Options:
    prefix = args.prefix
    if prefix is None:
        prefix = args.inputs[0].stem if len(args.inputs) == 1 else "lidar_model"

    return Options(
        inputs=args.inputs,
        out_dir=args.out_dir,
        prefix=prefix,
        resolution=args.resolution,
        crs=args.crs,
        clip_bounds=args.bounds,
        dtm_strategy=args.dtm_strategy,
        ground_classes=args.ground_classes,
        ground_aggregation=args.ground_aggregation,
        exclude_classes=args.exclude_classes,
        dem_source=args.dem_source,
        fill_distance=args.fill_distance,
        fill_smoothing=args.fill_smoothing,
        chunk_size=args.chunk_size,
        max_cells=args.max_cells,
        allow_large_grid=args.allow_large_grid,
        hillshade=args.hillshade,
        overwrite=args.overwrite,
        nodata=args.nodata,
    )


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    options = options_from_args(args)

    outputs = run(options)
    print("\nCreated outputs:")
    for label, path in outputs.items():
        print(f"  {label}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
