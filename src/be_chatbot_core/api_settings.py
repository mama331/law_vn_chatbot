from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass
class APISettings:
    rag_config: Path = Path("config/rag.yaml")
    host: str = "127.0.0.1"
    port: int = 8000
    workers: int = 1


def load_api_settings(path: Path) -> APISettings:
    with path.open("r", encoding="utf-8") as file:
        raw: dict[str, Any] = yaml.safe_load(file) or {}

    return APISettings(
        rag_config=Path(raw.get("rag_config", APISettings.rag_config)),
        host=str(raw.get("host", APISettings.host)),
        port=int(raw.get("port", APISettings.port)),
        workers=int(raw.get("workers", APISettings.workers)),
    )
