from __future__ import annotations

from pathlib import Path

from lidar_elevation_toolkit import __version__
from lidar_elevation_toolkit import cli, hrdem, lidarbc, lidarbc_pipeline, models


def test_version_is_defined() -> None:
    assert __version__


def test_bounds_parser() -> None:
    bounds = models.parse_bounds("1,2,3,4")
    assert bounds.min_x == 1
    assert bounds.min_y == 2
    assert bounds.max_x == 3
    assert bounds.max_y == 4


def test_class_parser() -> None:
    assert models.parse_class_set("2,7,18") == {2, 7, 18}


def test_cli_parsers_build() -> None:
    assert cli.build_parser().prog == "lidar-elevation"
    assert models.build_parser().description
    assert lidarbc.build_parser().description
    assert lidarbc_pipeline.build_parser().description
    assert hrdem.build_parser().description


def test_default_output_paths_do_not_use_legacy_showcase_naming() -> None:
    query_args = lidarbc.build_parser().parse_args([])
    crop_args = hrdem.build_parser().parse_args([])
    pipeline_args = lidarbc_pipeline.build_parser().parse_args(["--query-only"])

    combined = " ".join(
        [
            str(query_args.out_dir),
            str(crop_args.out_dir),
            str(crop_args.prefix),
            str(pipeline_args.out_dir),
        ]
    )
    assert "de" + "mo" not in combined.lower()
    assert isinstance(query_args.out_dir, Path)
