"""Independent entry point: python generate_animations.py --config config.yaml."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from cme_spatiotemporal_event_tracking.animations import main

if __name__ == "__main__":
    raise SystemExit(main())
