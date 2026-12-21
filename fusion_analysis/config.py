from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final

from fusion_common import get_appdata_path
from loguru import logger as log
from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from pathlib import Path


class PlotterSettings(BaseModel):
    autocolor: bool = False
    antialias: bool = True
    default_heat_color: list[float] = Field(
        default_factory=lambda: [0.851, 0.275, 0.059]
    )
    default_cool_color: list[float] = Field(
        default_factory=lambda: [0.008, 0.518, 0.78]
    )


class AnalysisConfig(BaseModel):
    Plotter: PlotterSettings = Field(default_factory=PlotterSettings)
    recent_files: list[str] = Field(default_factory=list)
    last_dirs: dict[str, str] = Field(default_factory=dict)


def get_last_dir(cfg: AnalysisConfig, key: str) -> str:
    folder = cfg.last_dirs.get(key, "")
    return folder or ""


def set_last_dir(cfg: AnalysisConfig, key: str, path: Path) -> None:
    target = path if path.is_dir() else path.parent
    cfg.last_dirs[key] = str(target)


def record_recent_file(cfg: AnalysisConfig, path: Path, max_items: int = 5) -> None:
    resolved = str(path.resolve())
    deduped = [p for p in cfg.recent_files if p != resolved]
    cfg.recent_files = [resolved, *deduped][: max(1, max_items)]


APPDATA_PATH: Final[Path] = get_appdata_path("fusion-analysis")
DEFAULT_CONFIG_PATH: Final[Path] = APPDATA_PATH / "config.json"


def read_config(path: Path | None = None) -> AnalysisConfig:
    target = path if path is not None else DEFAULT_CONFIG_PATH
    if target.exists():
        try:
            cfg = AnalysisConfig.model_validate_json(target.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.opt(exception=True).bind(path=str(target), error=repr(exc)).warning(
                "Failed to read config.json, using default settings"
            )
        else:
            log.bind(path=str(target), **cfg.model_dump(mode="json")).info(
                "Loaded analysis configuration"
            )
            return cfg
    default_cfg = AnalysisConfig()
    write_config(default_cfg, path=target)
    return default_cfg


def write_config(
    cfg: AnalysisConfig | dict[str, Any], path: Path | None = None
) -> None:
    target = path if path is not None else DEFAULT_CONFIG_PATH
    validated = (
        cfg if isinstance(cfg, AnalysisConfig) else AnalysisConfig.model_validate(cfg)
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(validated.model_dump_json(indent=2), encoding="utf-8")
    log.bind(path=str(target), **validated.model_dump(mode="json")).info(
        "Saved analysis configuration"
    )
