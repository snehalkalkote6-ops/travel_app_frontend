"""Export the agent contracts and the API response shapes (JSON Schema) to contracts/agents/.

Run: python scripts/export_schemas.py        (also: make schemas)
Check only: python scripts/export_schemas.py --check   (exit 1 if a file is out of date)

Files in contracts/ change only through a pull request approved by both backend and ML (rule 3).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.schemas import API_MODELS, CONTRACT_MODELS  # noqa: E402

ALL_MODELS = {**CONTRACT_MODELS, **API_MODELS}

OUT_DIR = ROOT / "contracts" / "agents"
CONTRACT_VERSION = "1.5.0"  # 1.1.0 next_departures; 1.2.0 is_known; 1.3.0 voice_upload;
# 1.4.0 config.privacy (DPDP consent note); 1.5.0 alert_read (POST /v1/alerts/{id}/read),
# device_token_request (PUT /v1/me/device-token), delete_me_response (DELETE /v1/me)


def build_schema(name: str) -> dict[str, Any]:
    model = ALL_MODELS[name]
    schema = model.model_json_schema(by_alias=True)
    ordered: dict[str, Any] = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": f"https://travel-agent.local/contracts/agents/{name}.json",
        "version": CONTRACT_VERSION,
    }
    ordered.update(schema)
    return ordered


def render(name: str) -> str:
    return json.dumps(build_schema(name), indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str]) -> int:
    check_only = "--check" in argv
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stale: list[str] = []
    for name in ALL_MODELS:
        path = OUT_DIR / f"{name}.json"
        text = render(name)
        if check_only:
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                stale.append(path.name)
            continue
        path.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {path.relative_to(ROOT)}")
    if stale:
        print("out of date: " + ", ".join(stale) + "  (run: python scripts/export_schemas.py)")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
