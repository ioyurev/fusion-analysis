from __future__ import annotations

import csv
import math
from typing import TYPE_CHECKING

import numpy as np

from fusion_analysis.measurement_data import MeasurementData, SegmentTable

if TYPE_CHECKING:
    from pathlib import Path


def _parse_optional_temp(raw: str) -> float:
    cleaned = raw.strip()
    if not cleaned:
        return math.nan
    return float(cleaned.replace(",", "."))


def import_max6675_csv(path: Path) -> MeasurementData:
    """Импортирует CSV-лог двух термопар типа K из утилиты Nano MAX6675 Logger."""
    raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    meta: dict[str, str] = {}
    data_lines: list[str] = []

    for line in raw_lines:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            body = stripped[1:].strip()
            if "=" in body:
                k, v = body.split("=", maxsplit=1)  # noqa: PU001 — разбиение пары ключ=значение из шапки CSV
                meta[k.strip()] = v.strip()
            continue
        data_lines.append(stripped)

    if not data_lines:
        raise ValueError(
            f"Файл MAX6675 CSV не содержит заголовка и данных: {path.name}"
        )

    reader = csv.DictReader(data_lines)
    required = {"time_s", "t1_c", "t2_c"}
    if reader.fieldnames is None or not required.issubset(
        {name.strip() for name in reader.fieldnames if name}
    ):
        raise ValueError(
            "Неверный заголовок MAX6675 CSV: ожидаются колонки time_s, t1_c, t2_c"
        )

    time_s_list: list[float] = []
    t1_list: list[float] = []
    t2_list: list[float] = []
    bad_s1 = 0
    bad_s2 = 0

    for row in reader:
        raw_t = (row.get("time_s") or "").strip()
        if not raw_t:
            continue
        try:
            t_val = float(raw_t.replace(",", "."))
            v1 = _parse_optional_temp(row.get("t1_c") or "")
            v2 = _parse_optional_temp(row.get("t2_c") or "")
        except ValueError as exc:
            raise ValueError(
                f"Некорректная числовая строка в MAX6675 CSV: {exc}"
            ) from exc

        s1 = (row.get("status_1") or "").strip().upper()
        s2 = (row.get("status_2") or "").strip().upper()
        if s1 and s1 != "OK":
            bad_s1 += 1
        if s2 and s2 != "OK":
            bad_s2 += 1
        time_s_list.append(t_val)
        t1_list.append(v1)
        t2_list.append(v2)

    if not time_s_list:
        raise ValueError(f"В файле MAX6675 CSV нет строк измерений: {path.name}")

    seg: SegmentTable = {
        "Time": np.array(time_s_list, dtype=float) / 60.0,
        "Temp.": np.array(t1_list, dtype=float),
        "Temp. 2": np.array(t2_list, dtype=float),
    }

    comment_parts: list[str] = []
    for key, label in (
        ("started_at", "Старт"),
        ("port", "Порт"),
        ("offset_1_c", "offset_1"),
        ("offset_2_c", "offset_2"),
    ):
        val = meta.get(key)
        if val:
            suffix = " °C" if key.startswith("offset_") else ""
            comment_parts.append(f"{label}: {val}{suffix}")
    if bad_s1 or bad_s2:
        comment_parts.append(f"Сбои каналов: T1={bad_s1}, T2={bad_s2}")

    return MeasurementData(
        segments=[seg],
        info={
            "EXO": "+",
            "sample": path.stem,
            "instrument": "Arduino Nano + 2x MAX6675",
            "comment": "; ".join(comment_parts),
        },
        units={
            "Time": "min",
            "Temp.": "°C",
            "Temp. 2": "°C",
        },
        hasMassData=False,
        source_path=path,
        available_channels=["Temp.", "Temp. 2"],
    )
