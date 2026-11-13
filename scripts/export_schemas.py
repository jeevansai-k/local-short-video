"""Write JSON Schemas of the project/story files to docs/schemas/ (for editors and validation)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from reelforge.schemas.brief import Brief  # noqa: E402
from reelforge.schemas.project import ProjectConfig  # noqa: E402
from reelforge.schemas.script import Script  # noqa: E402
from reelforge.schemas.settings import AppSettings  # noqa: E402
from reelforge.schemas.state import StoryState, Timeline  # noqa: E402

MODELS = {
    "brief.schema.json": Brief,
    "script.schema.json": Script,
    "state.schema.json": StoryState,
    "timeline.schema.json": Timeline,
    "project_config.schema.json": ProjectConfig,
    "app_settings.schema.json": AppSettings,
}


def main() -> int:
    out = ROOT / "docs" / "schemas"
    out.mkdir(parents=True, exist_ok=True)
    for name, model in MODELS.items():
        (out / name).write_text(json.dumps(model.model_json_schema(), indent=2) + "\n", encoding="utf-8")
        print("wrote", out / name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
