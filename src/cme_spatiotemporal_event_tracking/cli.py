"""Command-line entry point. All processing choices live in config.yaml."""

import argparse
from pathlib import Path
import sys

import yaml

from .config import load_config
from .pipeline import run_pipeline


def main(argv=None):
    parser = argparse.ArgumentParser(description="Extract exact polygon boundaries from CME masks.")
    parser.add_argument("--config", type=Path, default=Path(__file__).resolve().parents[2] / "config.yaml",
                        help="YAML configuration path (default: repository config.yaml)")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        summary = run_pipeline(config)
    except (OSError, ValueError, yaml.YAMLError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 1 if summary["errors"] else 0
