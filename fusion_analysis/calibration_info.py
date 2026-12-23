from __future__ import annotations

import html
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
from fusion_common import (
    AdditivePolynomialCalibration,
    CalibrationType,
    DirectPolynomialCalibration,
    IdentityCalibration,
    LookupSplineCalibration,
    PiecewisePolynomialSensorModel,
    PolynomialSensorModel,
)
from loguru import logger as log

if TYPE_CHECKING:
    from fusion_common import MeasurementRecord

CALIBRATION_TYPE_LABELS: dict[CalibrationType, str] = {
    CalibrationType.OFFSET: "Смещение (постоянная поправка)",
    CalibrationType.LINEAR: "Линейная",
    CalibrationType.QUADRATIC: "Квадратичная",
    CalibrationType.PIECEWISE: "Кусочно-линейная",
}


@dataclass(frozen=True)
class ExtrapolationInfo:
    """Результат проверки выхода температур записи за диапазон реперов."""

    has_extrapolation: bool
    warning: str


@dataclass(frozen=True)
class CalibrationStandardRow:
    """Строка таблицы реперной точки калибровки температуры."""

    name: str
    t_theor: float
    t_exp: float
    delta_t: float
    residual: float | None


@dataclass(frozen=True)
class TemperatureTractSummary:
    """Сводка параметров термопары, CJC и калибровки температурного канала."""

    sensor_short_name: str | None = None
    sensor_name: str | None = None
    sensor_description: str = ""
    sensor_emf_range: tuple[float, float] | None = None
    sensor_segments_count: int | None = None
    cjc_temp_c: float | None = None
    cjc_e_cold_mv: float | None = None
    cal_status: str = "Нет данных (импорт)"
    cal_type_key: str = ""
    cal_type_label: str = ""
    cal_description: str = ""
    cal_formula: str = ""
    cal_valid_range: tuple[float, float] | None = None
    cal_r_squared: float | None = None
    cal_sec: float | None = None
    cal_expanded_unc: float | None = None
    cal_max_abs_error: float | None = None
    cal_standards: tuple[CalibrationStandardRow, ...] = ()
    cal_curve_x: tuple[float, ...] = ()
    cal_curve_y: tuple[float, ...] = ()
    extrapolation_warning: str = ""
    has_extrapolation: bool = False


def _compute_extrapolation_info(
    cal_type_key: str,
    valid_range: tuple[float, float] | None,
    temp_values: np.ndarray | None,
) -> ExtrapolationInfo:
    if valid_range is None or temp_values is None or len(temp_values) == 0:
        return ExtrapolationInfo(has_extrapolation=False, warning="")
    finite = temp_values[np.isfinite(temp_values)]
    if len(finite) == 0:
        return ExtrapolationInfo(has_extrapolation=False, warning="")
    rng_lo, rng_hi = valid_range
    t_min = float(np.min(finite))
    t_max = float(np.max(finite))
    if t_min >= rng_lo and t_max <= rng_hi:
        return ExtrapolationInfo(has_extrapolation=False, warning="")
    span_s = f"{t_min:.1f}–{t_max:.1f} °C"
    rng_s = f"{rng_lo:.1f}–{rng_hi:.1f} °C"
    if cal_type_key == CalibrationType.PIECEWISE.value:
        return ExtrapolationInfo(
            has_extrapolation=True,
            warning=(
                f"Температуры опыта ({span_s}) выходят за диапазон реперов ({rng_s}); "
                "вне диапазона удерживается краевая поправка."
            ),
        )
    extra = (
        " Для квадратичной модели возможны заметные искажения."
        if cal_type_key == CalibrationType.QUADRATIC.value
        else ""
    )
    return ExtrapolationInfo(
        has_extrapolation=True,
        warning=(
            f"Экстраполяция: температуры опыта ({span_s}) выходят за диапазон реперов "
            f"({rng_s}).{extra}"
        ),
    )


def extract_temperature_tract_summary(
    record: MeasurementRecord | None,
    temp_values: np.ndarray | None = None,
) -> TemperatureTractSummary:
    """Извлекает read-only сводку термопары, CJC и калибровки из дескриптора температуры."""
    if record is None:
        return TemperatureTractSummary()

    desc = None
    for key in ("temperature", "temp_1", "Temp."):
        cand = record.get_descriptor(key)
        if cand is not None:
            desc = cand
            break
    if desc is None:
        return TemperatureTractSummary(cal_status="Нет температурного канала")

    sensor = desc.sensor
    s_short: str | None = None
    s_name: str | None = None
    s_desc = ""
    s_range: tuple[float, float] | None = None
    s_segs: int | None = None
    if sensor is not None:
        s_short = sensor.display_short_name
        s_name = sensor.name
        s_desc = sensor.description
        if isinstance(sensor, (PolynomialSensorModel, PiecewisePolynomialSensorModel)):
            s_range = (float(sensor.emf_min_mv), float(sensor.emf_max_mv))
        if isinstance(sensor, PiecewisePolynomialSensorModel):
            s_segs = len(sensor.segments)

    cjc_t = float(desc.cjc.temperature) if desc.cjc is not None else None
    cjc_e = float(desc.cjc.e_cold) if desc.cjc is not None else None

    cal = desc.calibration
    if cal is None:
        return TemperatureTractSummary(
            sensor_short_name=s_short,
            sensor_name=s_name,
            sensor_description=s_desc,
            sensor_emf_range=s_range,
            sensor_segments_count=s_segs,
            cjc_temp_c=cjc_t,
            cjc_e_cold_mv=cjc_e,
            cal_status="Не указана",
        )
    if isinstance(cal, IdentityCalibration):
        return TemperatureTractSummary(
            sensor_short_name=s_short,
            sensor_name=s_name,
            sensor_description=s_desc,
            sensor_emf_range=s_range,
            sensor_segments_count=s_segs,
            cjc_temp_c=cjc_t,
            cjc_e_cold_mv=cjc_e,
            cal_status="Выключена",
            cal_formula=cal.to_formula_str(),
        )
    if isinstance(cal, DirectPolynomialCalibration):
        return TemperatureTractSummary(
            sensor_short_name=s_short,
            sensor_name=s_name,
            sensor_description=s_desc,
            sensor_emf_range=s_range,
            sensor_segments_count=s_segs,
            cjc_temp_c=cjc_t,
            cjc_e_cold_mv=cjc_e,
            cal_status="Прямой полином (архив)",
            cal_formula=cal.to_formula_str(),
        )
    if isinstance(cal, LookupSplineCalibration):
        rng_l = (float(min(cal.t_exp_points)), float(max(cal.t_exp_points)))
        extrap = _compute_extrapolation_info("lookup", rng_l, temp_values)
        return TemperatureTractSummary(
            sensor_short_name=s_short,
            sensor_name=s_name,
            sensor_description=s_desc,
            sensor_emf_range=s_range,
            sensor_segments_count=s_segs,
            cjc_temp_c=cjc_t,
            cjc_e_cold_mv=cjc_e,
            cal_status="Таблично-сплайновая",
            cal_formula=cal.to_formula_str(),
            cal_valid_range=rng_l,
            extrapolation_warning=extrap.warning,
            has_extrapolation=extrap.has_extrapolation,
        )
    if isinstance(cal, AdditivePolynomialCalibration):
        t_key = cal.calibration_type.value
        t_lbl = CALIBRATION_TYPE_LABELS.get(cal.calibration_type, t_key)
        valid_rng = cal.valid_temp_range
        r_sq: float | None = None
        sec_v: float | None = None
        unc_v: float | None = None
        max_err: float | None = None
        residuals: list[float] = []
        try:
            st = cal.calculate_statistics()
            r_sq = st.r_squared
            sec_v = st.sec
            unc_v = st.expanded_uncertainty
            max_err = st.max_abs_error
            residuals = list(st.residuals)
        except ValueError as exc:
            log.bind(calibration=cal.name, error=str(exc)).warning(
                "Could not compute calibration statistics for display"
            )
        rows = tuple(
            CalibrationStandardRow(
                name=std.name,
                t_theor=float(std.t_theor),
                t_exp=float(std.t_exp),
                delta_t=float(std.t_theor - std.t_exp),
                residual=float(residuals[i]) if i < len(residuals) else None,
            )
            for i, std in enumerate(cal.standards)
        )
        curve_x: tuple[float, ...] = ()
        curve_y: tuple[float, ...] = ()
        if valid_rng is not None:
            r_lo, r_hi = valid_rng
            span = max(20.0, 0.1 * (r_hi - r_lo))
            xs = np.linspace(r_lo - span, r_hi + span, 160)
            ys = np.asarray(cal.apply(xs), dtype=float) - xs
            curve_x = tuple(float(v) for v in xs.tolist())
            curve_y = tuple(float(v) for v in ys.tolist())
        extrap = _compute_extrapolation_info(t_key, valid_rng, temp_values)
        status_label = cal.name.strip() or t_lbl
        return TemperatureTractSummary(
            sensor_short_name=s_short,
            sensor_name=s_name,
            sensor_description=s_desc,
            sensor_emf_range=s_range,
            sensor_segments_count=s_segs,
            cjc_temp_c=cjc_t,
            cjc_e_cold_mv=cjc_e,
            cal_status=status_label,
            cal_type_key=t_key,
            cal_type_label=t_lbl,
            cal_description=cal.description,
            cal_formula=cal.to_formula_str(),
            cal_valid_range=valid_rng,
            cal_r_squared=r_sq,
            cal_sec=sec_v,
            cal_expanded_unc=unc_v,
            cal_max_abs_error=max_err,
            cal_standards=rows,
            cal_curve_x=curve_x,
            cal_curve_y=curve_y,
            extrapolation_warning=extrap.warning,
            has_extrapolation=extrap.has_extrapolation,
        )
    return TemperatureTractSummary()


def is_temp_outside_calibration(
    summary: TemperatureTractSummary | None,
    temp_c: float | None,
) -> bool:
    """Проверяет, выходит ли температура точки за диапазон калибровочных реперов."""
    if summary is None or temp_c is None or summary.cal_valid_range is None:
        return False
    rng_lo, rng_hi = summary.cal_valid_range
    return temp_c < rng_lo or temp_c > rng_hi


def format_tract_compact_rows(
    summary: TemperatureTractSummary,
) -> list[tuple[str, str]]:
    """Формирует компактные пары (подпись, значение) для паспорта и сводной панели."""
    rows: list[tuple[str, str]] = []
    if summary.sensor_short_name:
        rows.append(("Термопара", summary.sensor_short_name))
    if summary.cjc_temp_c is not None:
        e_part = (
            f" ({summary.cjc_e_cold_mv:.3f} мВ)"
            if summary.cjc_e_cold_mv is not None
            else ""
        )
        rows.append(("Холодный спай", f"{summary.cjc_temp_c:.1f} °C{e_part}"))
    rows.append(("Калибровка", summary.cal_status))
    if summary.cal_valid_range is not None:
        lo, hi = summary.cal_valid_range
        rows.append(("Реперы T", f"{lo:.1f}–{hi:.1f} °C"))
    if summary.cal_r_squared is not None or summary.cal_expanded_unc is not None:
        parts: list[str] = []
        if summary.cal_r_squared is not None:
            parts.append(f"R²={summary.cal_r_squared:.4f}")
        if summary.cal_expanded_unc is not None:
            parts.append(f"U=±{summary.cal_expanded_unc:.2f} °C")
        rows.append(("Качество", " | ".join(parts)))
    return rows


def format_tract_html_suffix(summary: TemperatureTractSummary) -> str:
    """Форматирует HTML-строки температурного тракта для карточки паспорта."""
    lines = [
        f'<span style="color:#64748B;">{html.escape(k)}:</span> <b>{html.escape(v)}</b>'
        for k, v in format_tract_compact_rows(summary)
    ]
    if summary.extrapolation_warning:
        lines.append(
            '<span style="color:#B45309;"><b>'
            f"{html.escape(summary.extrapolation_warning)}</b></span>"
        )
    return "<br>".join(lines)
