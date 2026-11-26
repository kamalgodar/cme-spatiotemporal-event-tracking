"""Run from a checkout with: python main.py --config config.yaml."""

from pathlib import Path
import sys

# Keep the root entry point usable without first installing this project.
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from cme_spatiotemporal_event_tracking.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
