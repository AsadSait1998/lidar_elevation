#!/usr/bin/env python3
"""Query LiDARBC for point cloud, DSM, and DEM files near a coordinate."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any


FEATURE_SERVER = (
    "https://services6.arcgis.com/ubm4tcTYICKBpist/arcgis/rest/services/"
    "LiDAR_BC_S3_Public/FeatureServer"
)

LAYERS = {
    "pointcloud": {
        "ids": [4],
        "fields": (
            "OBJECTID,filename,maptile,year,projection,density,classes,s3Url,"
            "s3RptUrl,oper_name"
        ),
    },
    "dsm": {
        "ids": [1, 2, 3],
        "fields": "OBJECTID,filename,maptile,year,projection,spacing,s3Url,oper_name",
    },
    "dem": {
        "ids": [5, 6],
        "fields": "OBJECTID,filename,maptile,year,projection,spacing,s3Url,oper_name",
    },
}


@dataclass(frozen=True)
class QueryOptions:
    lon: float
    lat: float
    out_dir: Path
    prefix: str
    preferred_year: int | None
    download: set[str]
    overwrite: bool


def fetch_json(url: str) -> dict[str, Any]:
    request = urllib.request.Request(url, headers={"User-Agent": "lidarbc-query/1.0"})
    with urllib.request.urlopen(request, timeout=90) as response:
        return json.loads(response.read().decode("utf-8"))


def query_layer(layer_id: int, lon: float, lat: float, out_fields: str) -> list[dict[str, Any]]:
    params = urllib.parse.urlencode(
        {
            "f": "json",
            "where": "1=1",
            "geometry": f"{lon},{lat}",
            "geometryType": "esriGeometryPoint",
            "inSR": "4326",
            "spatialRel": "esriSpatialRelIntersects",
            "outFields": out_fields,
            "returnGeometry": "false",
            "resultRecordCount": "100",
        }
    )
    data = fetch_json(f"{FEATURE_SERVER}/{layer_id}/query?{params}")
    if "error" in data:
        raise SystemExit(f"ArcGIS query failed for layer {layer_id}: {data['error']}")

    records: list[dict[str, Any]] = []
    for feature in data.get("features", []):
        attrs = feature.get("attributes", {})
        attrs["source_layer"] = layer_id
        records.append(attrs)
    return records


def record_sort_key(preferred_year: int | None, record: dict[str, Any]) -> tuple[int, int, int]:
    year = int(record.get("year") or 0)
    preferred = 0 if preferred_year is not None and year == preferred_year else 1
    return (preferred, -year, int(record.get("OBJECTID") or 0))


def choose_record(records: list[dict[str, Any]], preferred_year: int | None) -> dict[str, Any] | None:
    if not records:
        return None
    return sorted(records, key=lambda record: record_sort_key(preferred_year, record))[0]


def query_lidarbc(options: QueryOptions) -> dict[str, Any]:
    results: dict[str, Any] = {
        "source": {
            "name": "LiDARBC Open LiDAR Data Index",
            "feature_server": FEATURE_SERVER,
            "portal": "https://lidar.gov.bc.ca/pages/download-discovery",
            "catalogue_lidar": "https://catalogue.data.gov.bc.ca/dataset/d08b2795-d192-4377-8056-eccef50296e6",
            "catalogue_portal": "https://catalogue.data.gov.bc.ca/dataset/cc11fb58-4837-4d6f-b783-95173e040983",
            "licence": "Open Government Licence - British Columbia",
        },
        "query": {
            "longitude": options.lon,
            "latitude": options.lat,
            "preferred_year": options.preferred_year,
        },
        "records": {},
        "selected": {},
        "downloads": {},
    }

    for product, config in LAYERS.items():
        records: list[dict[str, Any]] = []
        for layer_id in config["ids"]:
            records.extend(query_layer(layer_id, options.lon, options.lat, config["fields"]))

        selected = choose_record(records, options.preferred_year)
        results["records"][product] = records
        results["selected"][product] = selected

    return results


def safe_filename(name: str) -> str:
    return "".join(char if char.isalnum() or char in ".-_" else "_" for char in name)


def head_size(url: str) -> int | None:
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "lidarbc-query/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            value = response.headers.get("Content-Length")
    except Exception:
        return None
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def download_file(url: str, out_path: Path, overwrite: bool) -> dict[str, Any]:
    if out_path.exists() and not overwrite:
        return {"path": str(out_path), "skipped": True, "reason": "exists"}

    request = urllib.request.Request(url, headers={"User-Agent": "lidarbc-query/1.0"})
    with urllib.request.urlopen(request, timeout=120) as response:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        total = response.headers.get("Content-Length")
        with out_path.open("wb") as output:
            copied = 0
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                output.write(chunk)
                copied += len(chunk)
                if total:
                    pct = copied / int(total) * 100
                    print(f"\rDownloading {out_path.name}: {pct:5.1f}%", end="", file=sys.stderr)
            if total:
                print(file=sys.stderr)
    return {"path": str(out_path), "skipped": False}


def maybe_download(results: dict[str, Any], options: QueryOptions) -> None:
    if not options.download:
        return

    downloads_dir = options.out_dir / "downloads"
    for product in sorted(options.download):
        selected = results["selected"].get(product)
        if not selected:
            print(f"No selected {product} record to download.", file=sys.stderr)
            continue
        url = selected.get("s3Url")
        if not url:
            print(f"Selected {product} record has no s3Url.", file=sys.stderr)
            continue

        filename = safe_filename(str(selected.get("filename") or Path(urllib.parse.urlparse(url).path).name))
        out_path = downloads_dir / product / filename
        info = download_file(url, out_path, options.overwrite)
        info["url"] = url
        info["bytes"] = out_path.stat().st_size if out_path.exists() else None
        results["downloads"][product] = info

        if product == "pointcloud" and selected.get("s3RptUrl"):
            report_url = selected["s3RptUrl"]
            report_name = safe_filename(Path(urllib.parse.urlparse(report_url).path).name)
            report_path = downloads_dir / "reports" / report_name
            report_info = download_file(report_url, report_path, options.overwrite)
            report_info["url"] = report_url
            report_info["bytes"] = report_path.stat().st_size if report_path.exists() else None
            results["downloads"]["accuracy_report"] = report_info


def parse_downloads(raw: str) -> set[str]:
    allowed = {"pointcloud", "dsm", "dem"}
    if not raw:
        return set()
    requested = {item.strip().lower() for item in raw.split(",") if item.strip()}
    unknown = requested - allowed
    if unknown:
        raise argparse.ArgumentTypeError(
            f"Unknown download product(s): {', '.join(sorted(unknown))}. "
            f"Use one or more of: {', '.join(sorted(allowed))}."
        )
    return requested


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Find LiDARBC point cloud, DSM, and DEM records at a WGS84 coordinate.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--lon", type=float, default=-115.063, help="Longitude in WGS84.")
    parser.add_argument("--lat", type=float, default=49.504, help="Latitude in WGS84.")
    parser.add_argument("--preferred-year", type=int, default=2022, help="Prefer records from this acquisition year.")
    parser.add_argument("--out-dir", type=Path, default=Path("outputs/lidarbc_fernie"), help="Output folder.")
    parser.add_argument("--prefix", default="lidarbc_fernie", help="Manifest filename prefix.")
    parser.add_argument(
        "--download",
        type=parse_downloads,
        default=set(),
        help="Comma-separated products to download: pointcloud,dsm,dem. Leave empty for manifest-only.",
    )
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing downloaded files.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    options = QueryOptions(
        lon=args.lon,
        lat=args.lat,
        out_dir=args.out_dir,
        prefix=args.prefix,
        preferred_year=args.preferred_year,
        download=args.download,
        overwrite=args.overwrite,
    )

    results = query_lidarbc(options)
    for product, selected in results["selected"].items():
        if selected is None:
            print(f"{product}: no record found")
            continue
        size = head_size(selected["s3Url"]) if selected.get("s3Url") else None
        selected["content_length_bytes"] = size
        print(f"{product}: {selected.get('filename')} ({selected.get('year')})")
        print(f"  {selected.get('s3Url')}")
        if size:
            print(f"  size: {size / (1024 * 1024):.1f} MiB")

    maybe_download(results, options)

    options.out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = options.out_dir / f"{options.prefix}_manifest.json"
    manifest_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nManifest: {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
