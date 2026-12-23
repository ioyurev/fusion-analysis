from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from fusion_analysis.helpers import (
    _estimate_wing_slope,
    derivative_data,
    round_significant,
)

_CANONICAL_UNIT_MAP: dict[str, str] = {
    "mv": "мВ",
    "V": "В",
    "v": "В",
    "mw": "мВт",
    "W": "Вт",
    "w": "Вт",
    "mw/mg": "мВт/мг",
    "j": "Дж",
    "mj": "мДж",
    "j/g": "Дж/г",
}


@dataclass(frozen=True)
class GlassTransitionMetrics:
    """Характеристики ступени стеклования по Svoboda & Malek (2018), ур. (12.3) и (12.7)."""

    tg_mid: float
    t_inflection: float
    t_fictive: float
    delta_y_step: float


@dataclass(frozen=True)
class MeltingRangeMetrics:
    """Метрики интервала плавления и тепловой релаксации по Hildal & Perepezko (2018)."""

    t_init_dev: float
    t_return_dev: float
    tau_relax_sec: float
    temp_lag_corrected: float


@dataclass(frozen=True)
class PeakQuantity:
    """Численная величина интегрального эффекта пика с единицей измерения (без pint)."""

    magnitude: float
    units: str

    def __str__(self) -> str:
        return f"{self.magnitude:g} {self.units}".strip()


def normalize_unit_symbol(unit_raw: str) -> str:
    """Приводит строковое обозначение единицы к каноническому виду СИ (В, мВ, Вт, мВт, Дж, мДж, Дж/г)."""
    cleaned = str(unit_raw).strip().replace(" ", "")
    if cleaned in _CANONICAL_UNIT_MAP:
        return _CANONICAL_UNIT_MAP[cleaned]
    return _CANONICAL_UNIT_MAP.get(cleaned.lower(), cleaned)


def format_peak_quantity(
    raw_integral_min: float,
    y_unit_raw: str,
    sign_factor: int,
    mass_mg: float | None = None,
) -> PeakQuantity:
    """Переводит интеграл по времени из минут в секунды и формирует физическую единицу площади."""
    area_sec = abs(float(raw_integral_min)) * 60.0
    u_norm = normalize_unit_symbol(y_unit_raw)

    if u_norm == "мВт/мг":
        val = round_significant(area_sec, 3) * sign_factor
        return PeakQuantity(magnitude=val, units="Дж/г")

    if u_norm == "мВт":
        if mass_mg is not None and mass_mg > 0.0:
            val = round_significant(area_sec / float(mass_mg), 3) * sign_factor
            return PeakQuantity(magnitude=val, units="Дж/г")
        val = round_significant(area_sec, 3) * sign_factor
        return PeakQuantity(magnitude=val, units="мДж")

    if u_norm == "Вт":
        if mass_mg is not None and mass_mg > 0.0:
            val = (
                round_significant((area_sec * 1000.0) / float(mass_mg), 3) * sign_factor
            )
            return PeakQuantity(magnitude=val, units="Дж/г")
        val = round_significant(area_sec, 3) * sign_factor
        return PeakQuantity(magnitude=val, units="Дж")

    base_u = f"{u_norm}·с" if u_norm else "с"
    if mass_mg is not None and mass_mg > 0.0:
        val = round_significant(area_sec / float(mass_mg), 3) * sign_factor
        return PeakQuantity(magnitude=val, units=f"{base_u}/мг")

    val = round_significant(area_sec, 3) * sign_factor
    return PeakQuantity(magnitude=val, units=base_u)


def fraser_suzuki_curve(
    x: np.ndarray,
    height: float,
    center: float,
    fwhm: float,
    asymmetry: float,
) -> np.ndarray:
    """Асимметричный профиль пика Фрейзера-Сузуки по ур. (12.20) Svoboda & Malek (2018)."""
    x_arr = np.asarray(x, dtype=float)
    w = max(1e-9, abs(float(fwhm)))
    u = (x_arr - float(center)) / w
    a3 = float(asymmetry)
    if abs(a3) < 1e-5:
        return float(height) * np.exp(-4.0 * math.log(2.0) * (u**2))

    arg = 1.0 + 2.0 * a3 * u
    out = np.zeros_like(x_arr, dtype=float)
    valid = arg > 1e-12
    log_term = np.log(arg[valid])
    out[valid] = float(height) * np.exp(-(math.log(2.0) / (a3**2)) * (log_term**2))
    return out


def estimate_fraser_suzuki_asymmetry(
    x_arr: np.ndarray,
    dev_arr: np.ndarray,
    peak_idx: int,
) -> float:
    """Оценивает параметр асимметрии Фрейзера-Сузуки a3 = ln(w_right / w_left) на полувысоте пика."""
    if len(x_arr) < 3 or peak_idx <= 0 or peak_idx >= len(x_arr) - 1:
        return 0.0
    half_h = 0.5 * float(dev_arr[peak_idx])
    if half_h <= 1e-12:
        return 0.0
    above = np.where(dev_arr >= half_h)[0]  # noqa: MI001
    if len(above) < 2:
        return 0.0
    x_left = float(x_arr[int(above[0])])  # noqa: MI001
    x_right = float(x_arr[int(above[-1])])  # noqa: MI001
    x_peak = float(x_arr[peak_idx])
    w_left = abs(x_peak - x_left)
    w_right = abs(x_right - x_peak)
    if w_left <= 1e-9 or w_right <= 1e-9:
        return 0.0
    return float(np.clip(math.log(w_right / w_left), -1.5, 1.5))


def compute_glass_transition_metrics(
    temp_full: np.ndarray,
    y_full: np.ndarray,
    i1: int,
    i2: int,
) -> GlassTransitionMetrics:
    """Вычисляет Tg_mid (ур. 12.3), T_infl и фиктивную температуру Tf Мойнхана (ур. 12.7)."""
    t_arr = np.asarray(temp_full, dtype=float)
    y_arr = np.asarray(y_full, dtype=float)
    t_seg = t_arr[i1 : i2 + 1]
    y_seg = y_arr[i1 : i2 + 1]
    if len(t_seg) < 2:
        val_t = float(t_seg[0]) if len(t_seg) else 0.0  # noqa: MI001
        return GlassTransitionMetrics(
            tg_mid=val_t, t_inflection=val_t, t_fictive=val_t, delta_y_step=0.0
        )

    b_g = _estimate_wing_slope(t_arr, y_arr, i1, is_left=True)
    b_l = _estimate_wing_slope(t_arr, y_arr, i2, is_left=False)
    t1, t2 = float(t_arr[i1]), float(t_arr[i2])
    y1, y2 = float(y_arr[i1]), float(y_arr[i2])

    y_g = y1 + b_g * (t_seg - t1)
    y_l = y2 + b_l * (t_seg - t2)
    denom = y_l - y_g
    safe_denom = np.where(np.abs(denom) > 1e-9, denom, 1.0)
    cp_red = np.where(np.abs(denom) > 1e-9, (y_seg - y_g) / safe_denom, 0.5)

    mid_i = int(np.argmin(np.abs(cp_red - 0.5)))
    tg_mid = float(t_seg[mid_i])
    delta_step = float(denom[mid_i])

    dydt = np.abs(derivative_data(t_seg, y_seg))
    infl_i = int(np.argmax(dydt))
    t_infl = float(t_seg[infl_i])

    # Интеграл равных площадей Мойнхана (ур. 12.7 Svoboda & Malek, 2018)
    order = np.argsort(t_seg)
    t_sorted = t_seg[order]
    cp_sorted = np.clip(cp_red[order], -2.0, 5.0)
    t_star = float(t_sorted[-1])  # noqa: MI001
    t_zero = float(t_sorted[0])  # noqa: MI001
    integral_cp = float(np.trapezoid(cp_sorted, t_sorted))
    t_fictive = float(np.clip(t_star - integral_cp, t_zero, t_star))

    return GlassTransitionMetrics(
        tg_mid=tg_mid,
        t_inflection=t_infl,
        t_fictive=t_fictive,
        delta_y_step=delta_step,
    )


def compute_melting_range_and_tau_metrics(
    time_min: np.ndarray,
    temp_arr: np.ndarray,
    dev_arr: np.ndarray,
    peak_idx: int,
) -> MeltingRangeMetrics:
    """Вычисляет T_init, T_return, постоянную спада tau (с) и T(tp - tau) по реальному ходу T(t)."""
    t_m = np.asarray(time_min, dtype=float)
    temp_v = np.asarray(temp_arr, dtype=float)
    dev_v = np.asarray(dev_arr, dtype=float)
    if len(t_m) < 2 or len(temp_v) < 2:
        v0 = float(temp_v[0]) if len(temp_v) else 0.0  # noqa: MI001
        return MeltingRangeMetrics(
            t_init_dev=v0,
            t_return_dev=v0,
            tau_relax_sec=0.0,
            temp_lag_corrected=v0,
        )

    max_dev = float(dev_v[peak_idx]) if 0 <= peak_idx < len(dev_v) else 0.0
    threshold = max(1e-9, 0.02 * max_dev)
    active_indices = np.where(dev_v >= threshold)[0]  # noqa: MI001
    if len(active_indices) >= 2:
        init_i = int(active_indices[0])  # noqa: MI001
        ret_i = int(active_indices[-1])  # noqa: MI001
    else:
        init_i = 0
        ret_i = len(temp_v) - 1

    t_init = float(temp_v[init_i])
    t_return = float(temp_v[ret_i])

    # Оценка постоянной времени экспоненциальной релаксации спада (после вершины пика)
    tail_dev = dev_v[peak_idx:]
    tail_time_min = t_m[peak_idx:]
    tau_sec = 0.0
    if len(tail_dev) >= 3 and max_dev > 1e-9:
        mask_80 = np.where(tail_dev <= 0.8 * max_dev)[0]  # noqa: MI001
        mask_20 = np.where(tail_dev <= 0.2 * max_dev)[0]  # noqa: MI001
        if len(mask_80) > 0 and len(mask_20) > 0:
            i80 = int(mask_80[0])  # noqa: MI001
            i20 = int(mask_20[0])  # noqa: MI001
            dt_min = float(tail_time_min[i20] - tail_time_min[i80])
            if dt_min > 0.0:
                tau_sec = (dt_min * 60.0) / math.log(0.8 / 0.2)

    t_peak_min = float(t_m[peak_idx])
    tau_min = tau_sec / 60.0
    t_corr_min = max(float(t_m[0]), t_peak_min - tau_min)  # noqa: MI001
    temp_corr = float(np.interp(t_corr_min, t_m, temp_v))

    return MeltingRangeMetrics(
        t_init_dev=t_init,
        t_return_dev=t_return,
        tau_relax_sec=tau_sec,
        temp_lag_corrected=temp_corr,
    )
