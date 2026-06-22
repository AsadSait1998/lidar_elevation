"""Coordinate-to-model workflow for LiDARBC point clouds."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from . import lidarbc, models


def selected_size(record: dict[str, Any] | None) -> int | None:
    if not record or not record.get("s3Url"):
        return None
    if record.get("content_length_bytes") is not None:
        return int(record["content_length_bytes"])
    size = lidarbc.head_size(record["s3Url"])
    if size is not None:
        record["content_length_bytes"] = size
    return size


def download_selected_product(
    results: dict[str, Any],
    product: str,
    out_dir: Path,
    overwrite: bool,
) -> dict[str, Any] | None:
    selected = results["selected"].get(product)
    if not selected:
        return None
    url = selected.get("s3Url")
    if not url:
        return None

    filename = lidarbc.safe_filename(str(selected.get("filename") or Path(url).name))
    out_path = out_dir / "source_data" / product / filename
    info = lidarbc.download_file(url, out_path, overwrite)
    info["url"] = url
    info["bytes"] = out_path.stat().st_size if out_path.exists() else None

    if product == "pointcloud" and selected.get("s3RptUrl"):
        report_url = selected["s3RptUrl"]
        report_name = lidarbc.safe_filename(Path(report_url).name)
        report_path = out_dir / "source_data" / "reports" / report_name
        report_info = lidarbc.download_file(report_url, report_path, overwrite)
        report_info["url"] = report_url
        report_info["bytes"] = report_path.stat().st_size if report_path.exists() else None
        info["accuracy_report"] = report_info

    return info


def run_pipeline(args: argparse.Namespace) -> dict[str, Any]:
    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    query_options = lidarbc.QueryOptions(
        lon=args.lon,
        lat=args.lat,
        out_dir=out_dir,
        prefix=args.prefix,
        preferred_year=args.preferred_year,
        download=set(),
        overwrite=args.overwrite,
    )
    results = lidarbc.query_lidarbc(query_options)

    for selected in results["selected"].values():
        selected_size(selected)

    manifest: dict[str, Any] = {
        "workflow": "lidarbc_coordinate_to_models",
        "query": results["query"],
        "source": results["source"],
        "selected": results["selected"],
        "downloads": {},
        "model_outputs": {},
    }

    if args.query_only:
        manifest_path = out_dir / f"{args.prefix}_workflow_manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return manifest

    pointcloud_info = download_selected_product(results, "pointcloud", out_dir, args.overwrite)
    if pointcloud_info is None:
        raise SystemExit("No LiDARBC point cloud record was found for that coordinate.")
    manifest["downloads"]["pointcloud"] = pointcloud_info

    if args.download_derived:
        for product in ("dsm", "dem"):
            info = download_selected_product(results, product, out_dir, args.overwrite)
            if info is not None:
                manifest["downloads"][product] = info

    pointcloud_path = Path(pointcloud_info["path"])
    model_options = models.Options(
        inputs=[pointcloud_path],
        out_dir=out_dir / "models",
        prefix=args.prefix,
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
    manifest["model_outputs"] = models.run(model_options)

    manifest_path = out_dir / f"{args.prefix}_workflow_manifest.json"
    manifest["workflow_manifest"] = str(manifest_path)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Find a LiDARBC point cloud by coordinate, download it, and generate DSM/DTM/DEM rasters.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--lon", type=float, default=-115.063, help="Longitude in WGS84.")
    parser.add_argument("--lat", type=float, default=49.504, help="Latitude in WGS84.")
    parser.add_argument("--preferred-year", type=int, default=2022, help="Prefer this acquisition year.")
    parser.add_argument("--out-dir", type=Path, default=Path("outputs/lidarbc_build"), help="Workflow output folder.")
    parser.add_argument("--prefix", default="lidarbc_build", help="Output filename prefix.")
    parser.add_argument("--query-only", action="store_true", help="Only write the workflow manifest; do not download.")
    parser.add_argument("--download-derived", action="store_true", help="Also download LiDARBC's derived DSM and DEM.")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing files.")

    parser.add_argument("-r", "--resolution", type=models.positive_float, default=1.0, help="Output raster cell size.")
    parser.add_argument("--crs", default="EPSG:26911", help="CRS for model outputs if LAS/LAZ metadata is missing.")
    parser.add_argument("--bounds", type=models.parse_bounds, help="Optional source-CRS bounds: min_x,min_y,max_x,max_y.")
    parser.add_argument(
        "--dtm-strategy",
        choices=["auto", "classified", "lowest"],
        default="auto",
        help="DTM generation strategy.",
    )
    parser.add_argument("--ground-classes", type=models.parse_class_set, default=models.parse_class_set("2"))
    parser.add_argument("--ground-aggregation", choices=["mean", "min", "max"], default="mean")
    parser.add_argument("--exclude-classes", type=models.parse_class_set, default=models.parse_class_set("7,18"))
    parser.add_argument("--dem-source", choices=["dtm", "dsm"], default="dtm")
    parser.add_argument("--fill-distance", type=models.nonnegative_float, default=5.0)
    parser.add_argument("--fill-smoothing", type=models.nonnegative_int, default=0)
    parser.add_argument("--chunk-size", type=models.positive_int, default=2_000_000)
    parser.add_argument("--max-cells", type=models.positive_int, default=30_000_000)
    parser.add_argument("--allow-large-grid", action="store_true")
    parser.add_argument("--hillshade", action="store_true")
    parser.add_argument("--nodata", type=float, default=models.DEFAULT_NODATA)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    manifest = run_pipeline(args)

    print("\nWorkflow result:")
    for name, selected in manifest.get("selected", {}).items():
        if selected:
            print(f"  {name}: {selected.get('filename')} ({selected.get('year')})")
    if manifest.get("workflow_manifest"):
        print(f"  manifest: {manifest['workflow_manifest']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
