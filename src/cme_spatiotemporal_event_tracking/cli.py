"""Command-line entry point. All processing choices live in config.yaml."""

import argparse
from pathlib import Path
import sys

import yaml

from .config import load_config
from .pipeline import run_stages


def main(argv=None):
    parser = argparse.ArgumentParser(description="Stage 1: spatial features. Stage 2: PA heights. Stage 3: height–time profiles. Stage 4: PA velocities.")
    parser.add_argument("--config", type=Path, default=Path(__file__).resolve().parents[2] / "config.yaml",
                        help="YAML configuration path (default: repository config.yaml)")
    parser.add_argument("--stage", choices=("all", "1", "2", "3", "4"), default=None,
                        help="Override pipeline.stage: 1=spatial features; 2=PA heights; 3=height–time profiles; 4=velocities; all=1 then 2 then 3 then 4")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config, stage=args.stage)
        summary = run_stages(config)
    except (OSError, ValueError, yaml.YAMLError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 1 if summary["errors"] else 0
