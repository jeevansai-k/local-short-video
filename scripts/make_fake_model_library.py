"""Create a tiny *fake* model library (valid file headers, a few KB each) so you
can try the Models page - folder scanning, type detection, VRAM estimates,
missing-companion warnings - without downloading anything.

Usage:
    python scripts/make_fake_model_library.py [target_folder]

Then add the printed folder in Models -> Model folders.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from reelforge.models.fakes import build_fake_library  # noqa: E402


def main() -> int:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "models" / "_fake_library"
    target.mkdir(parents=True, exist_ok=True)
    made = build_fake_library(target)
    print(f"Created {len(made)} fake model entries in:\n  {target.resolve()}")
    print("Add this folder in the web UI: Models -> Model folders -> Add.")
    print("These files are only headers; they cannot generate anything.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
