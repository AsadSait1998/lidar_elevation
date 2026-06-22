"""Unified command-line entry point for the LiDAR elevation toolkit."""

from __future__ import annotations

import argparse
import sys

from . import __version__
from . import hrdem, lidarbc, lidarbc_pipeline, models


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lidar-elevation",
        description="Professional LiDAR DSM, DTM, DEM, and public-data workflow toolkit.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subcommands = parser.add_subparsers(dest="command", required=True)

    subcommands.add_parser("models", help="Generate DSM, DTM, and DEM from LAS/LAZ files.")
    subcommands.add_parser("lidarbc-query", help="Find LiDARBC products at a coordinate.")
    subcommands.add_parser("lidarbc-build", help="Download LiDARBC point cloud data and generate models.")
    subcommands.add_parser("hrdem-crop", help="Crop public HRDEM DSM/DTM rasters.")
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    if not argv or argv[0] in {"-h", "--help"}:
        parser.print_help()
        return 0
    if argv[0] == "--version":
        print(f"lidar-elevation {__version__}")
        return 0

    command = argv[0]
    remainder = argv[1:]
    if command == "models":
        return models.main(remainder)
    if command == "lidarbc-query":
        return lidarbc.main(remainder)
    if command == "lidarbc-build":
        return lidarbc_pipeline.main(remainder)
    if command == "hrdem-crop":
        return hrdem.main(remainder)

    parser.error(f"Unknown command: {command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
