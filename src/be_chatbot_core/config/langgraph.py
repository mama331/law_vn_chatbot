from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass
class LangGraphSettings:
    rag_config: Path = Path("config/rag.yaml")
    min_sources: int = 1
    min_best_score: float = 0.2
    max_attempts: int = 3


def load_langgraph_settings(path: Path) -> LangGraphSettings:
    with path.open("r", encoding="utf-8") as file:
        raw: dict[str, Any] = yaml.safe_load(file) or {}

    return LangGraphSettings(
        rag_config=Path(raw.get("rag_config", LangGraphSettings.rag_config)),
        min_sources=int(raw.get("min_sources", LangGraphSettings.min_sources)),
        min_best_score=float(raw.get("min_best_score", LangGraphSettings.min_best_score)),
        max_attempts=int(raw.get("max_attempts", LangGraphSettings.max_attempts)),
    )
