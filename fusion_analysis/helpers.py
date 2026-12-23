from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
from PySide6 import QtWidgets

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

LINEAR_TYPE = 0
BEZIER_TYPE = 1
SIGMOIDAL_TYPE = 2
STEPPED_TYPE = 3


@dataclass(frozen=True)
class BaselineCurve:
    """Результат расчёта базовой линии пика."""

    values: np.ndarray
    expr: Callable[[float | np.ndarray], float | np.ndarray]


@dataclass(frozen=True)
class OnsetIndices:
    """Индексы точки касания и точки пересечения с базовой линией."""

    tangent_idx: int
    baseline_idx: int


def np_min_wo_infnan(array: np.ndarray) -> float:
    return float(np.nanmin(array[array != -np.inf]))


def error_message(message: str) -> None:
    QtWidgets.QMessageBox.critical(None, "Ошибка", message)


def warning_message(message: str) -> None:
    QtWidgets.QMessageBox.warning(None, "Предупреждение", message)


def configure_dialog_buttons(
    box: QtWidgets.QDialogButtonBox,
    accept_text: str = "Сохранить",
    reject_text: str = "Отмена",
) -> None:
    """Локализует стандартные кнопки Ok/Cancel в QDialogButtonBox понятными глаголами."""
    ok_btn = box.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
    if ok_btn is not None:
        ok_btn.setText(accept_text)
    cancel_btn = box.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
    if cancel_btn is not None:
        cancel_btn.setText(reject_text)


def baseline_temp(
    data_temp: Sequence[float] | np.ndarray,
    data_dta: Sequence[float] | np.ndarray,
) -> Callable[[float | np.ndarray], float | np.ndarray]:
    t_arr = np.asarray(data_temp, dtype=float)
    y_arr = np.asarray(data_dta, dtype=float)
    if len(t_arr) < 2:
        const_v = float(y_arr[0]) if len(y_arr) else 0.0  # noqa: MI001
        return lambda x: (
            np.full_like(x, const_v, dtype=float)
            if isinstance(x, np.ndarray)
            else const_v
        )
    order = np.argsort(t_arr)
    t_sorted = t_arr[order]
    y_sorted = y_arr[order]
    return lambda x: np.interp(x, t_sorted, y_sorted)


def centered_moving_average(y: np.ndarray, window: int) -> np.ndarray:
    """Гладкая фильтрация окном Ханна постоянной полуширины с касательным продолжением краёв (без колена у границ)."""
    arr = np.asarray(y, dtype=float)
    n = len(arr)
    w = max(1, int(window))
    if n <= 2 or w <= 1:
        return arr.copy()
    half = min(w // 2, max(1, n - 1))
    fit_pts = min(n, max(4, half // 2 + 2))

    x_l = np.arange(fit_pts, dtype=float)
    slope_l, _ = np.polyfit(x_l, arr[:fit_pts], 1)  # noqa: PU001
    left_pad = float(arr[0]) + slope_l * np.arange(-half, 0, dtype=float)  # noqa: MI001

    x_r = np.arange(fit_pts, dtype=float)
    slope_r, _ = np.polyfit(x_r, arr[n - fit_pts :], 1)  # noqa: PU001
    right_pad = float(arr[-1]) + slope_r * np.arange(1, half + 1, dtype=float)  # noqa: MI001

    padded = np.concatenate((left_pad, arr, right_pad))
    grid = np.arange(-half, half + 1, dtype=float)
    kernel = 0.5 * (1.0 + np.cos(np.pi * grid / (half + 1.0)))
    kernel /= float(np.sum(kernel))
    return np.asarray(np.convolve(padded, kernel, mode="valid"), dtype=float)


def calculate_speed(
    x: np.ndarray,
    y: np.ndarray | None,
    temp_smoothing_window: int = 15,
    speed_smoothing_window: int = 30,
) -> np.ndarray | None:
    """Рассчитывает сглаженную производную dy/dx (скорость нагрева dT/dt)."""
    if y is None:
        return None
    if len(x) < 2:
        return np.zeros_like(y, dtype=float)
    smooth_y = centered_moving_average(y, max(1, temp_smoothing_window))
    raw_speed = np.asarray(np.gradient(smooth_y, x), dtype=float)
    return centered_moving_average(raw_speed, max(1, speed_smoothing_window))


def find_nearest(array: Sequence[float] | np.ndarray, value: float) -> int:
    arr = np.asarray(array, dtype=float)
    return int(np.abs(arr - value).argmin())


def derivative_data(xdata: np.ndarray, ydata: np.ndarray) -> np.ndarray:
    """Вычисляет первую производную dy/dx без скрытого сглаживания."""
    x_arr = np.asarray(xdata, dtype=float)
    y_arr = np.asarray(ydata, dtype=float)
    if len(x_arr) < 2:
        return np.zeros_like(y_arr, dtype=float)
    dx = np.diff(x_arr)
    dy = np.diff(y_arr)
    span = float(np.ptp(x_arr))
    min_dx = max(1e-9, span / (len(x_arr) * 500.0))
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = np.where(np.abs(dx) >= min_dx, dy / dx, 0.0)
    return np.insert(ratio, 0, 0.0, axis=0)


def second_derivative_data(xdata: np.ndarray, ydata: np.ndarray) -> np.ndarray:
    """Вычисляет вторую производную d²y/dx² = d(dy/dx)/dx без скрытого сглаживания."""
    first_deriv = derivative_data(xdata, ydata)
    return derivative_data(xdata, first_deriv)


def round_significant(x: float, n: int) -> float:
    if x == 0.0:
        return 0.0
    return round(x, -math.floor(math.log10(abs(x))) + (n - 1))


def compute_padded_limits(
    arrays: Sequence[np.ndarray],
    pad_fraction: float = 0.05,
) -> tuple[float, float] | None:
    """Вычисляет пределы оси (vmin, vmax) с отступом и защитой от вырожденного диапазона."""
    finite_chunks: list[np.ndarray] = []
    for arr in arrays:
        a = np.asarray(arr, dtype=float)
        if a.size > 0:
            fin = a[np.isfinite(a)]
            if fin.size > 0:
                finite_chunks.append(fin)
    if not finite_chunks:
        return None
    vmin = float(min(float(np.min(c)) for c in finite_chunks))
    vmax = float(max(float(np.max(c)) for c in finite_chunks))
    span = vmax - vmin
    if span < 1e-9:
        delta = max(1.0, abs(vmin) * pad_fraction)
        return (vmin - delta, vmax + delta)
    margin = span * pad_fraction
    return (vmin - margin, vmax + margin)


def _estimate_wing_slope(
    x_arr: np.ndarray,
    y_arr: np.ndarray,
    idx: int,
    is_left: bool,
    wing_pts: int = 10,
) -> float:
    """Оценивает наклон базовой линии на крыле пика линейной регрессией по окну точек."""
    if is_left:
        lo = max(0, idx - wing_pts)
        hi = min(len(x_arr), idx + 2)
    else:
        lo = max(0, idx - 1)
        hi = min(len(x_arr), idx + wing_pts + 1)
    xs = x_arr[lo:hi]
    ys = y_arr[lo:hi]
    if len(xs) < 2 or float(np.ptp(xs)) < 1e-12:
        return 0.0
    slope, _ = np.polyfit(xs, ys, 1)  # noqa: PU001 — np.polyfit degree 1 returns (slope, intercept)
    return float(slope)


def make_peakbaseline(
    baselinetype: int,
    i1: int,
    i2: int,
    xdata: Sequence[float],
    ydata: Sequence[float],
) -> BaselineCurve:
    x_arr = np.asarray(xdata, dtype=float)
    y_arr = np.asarray(ydata, dtype=float)
    x_seg = x_arr[i1 : i2 + 1]
    y_seg = y_arr[i1 : i2 + 1]
    x1, x3 = float(x_arr[i1]), float(x_arr[i2])
    y1, y3 = float(y_arr[i1]), float(y_arr[i2])

    if baselinetype == LINEAR_TYPE:
        slope = (y3 - y1) / (x3 - x1) if abs(x3 - x1) > 1e-12 else 0.0
        intercept = y1 - x1 * slope

        def y_expr_lin(x: float | np.ndarray) -> float | np.ndarray:
            return intercept + slope * x

        return BaselineCurve(
            values=np.asarray(y_expr_lin(x_seg), dtype=float),
            expr=y_expr_lin,
        )

    b1 = _estimate_wing_slope(x_arr, y_arr, i1, is_left=True)
    b3 = _estimate_wing_slope(x_arr, y_arr, i2, is_left=False)

    if baselinetype == BEZIER_TYPE:
        a1 = y1 - x1 * b1
        a3 = y3 - x3 * b3
        if abs(b1 - b3) > 1e-6:
            x2_ctrl = float(np.clip((a3 - a1) / (b1 - b3), min(x1, x3), max(x1, x3)))
            y2_ctrl = a1 + b1 * x2_ctrl
        else:
            x2_ctrl = 0.5 * (x1 + x3)
            y2_ctrl = 0.5 * (y1 + y3)

        a_c = x1 - 2.0 * x2_ctrl + x3
        b_c = 2.0 * (x2_ctrl - x1)

        def t_expr(x: float | np.ndarray) -> float | np.ndarray:
            if abs(a_c) < 1e-12:
                return (x - x1) / (x3 - x1) if abs(x3 - x1) > 1e-12 else 0.0
            disc = np.maximum(0.0, b_c**2 - 4.0 * a_c * (x1 - x))
            return (-b_c + np.sqrt(disc)) / (2.0 * a_c)

        def y_expr_bez(x: float | np.ndarray) -> float | np.ndarray:
            t_val = np.clip(t_expr(x), 0.0, 1.0)
            return (
                (1.0 - t_val) ** 2 * y1
                + 2.0 * (1.0 - t_val) * t_val * y2_ctrl
                + t_val**2 * y3
            )

        return BaselineCurve(
            values=np.asarray(y_expr_bez(x_seg), dtype=float),
            expr=y_expr_bez,
        )

    if baselinetype == SIGMOIDAL_TYPE:
        # Уравнение (71) Haines et al. (1998): y_base = (1 - alpha)*y_pre + alpha*y_post
        y_pre = y1 + b1 * (x_seg - x1)
        y_post = y3 + b3 * (x_seg - x3)
        span_x = x3 - x1
        alpha = (
            np.clip((x_seg - x1) / span_x, 0.0, 1.0)
            if abs(span_x) > 1e-12
            else np.zeros_like(x_seg)
        )
        y_base = (1.0 - alpha) * y_pre + alpha * y_post
        for _ in range(3):
            diff = np.abs(y_seg - y_base)
            dx_steps = np.diff(x_seg)
            trap_steps = 0.5 * (diff[:-1] + diff[1:]) * np.abs(dx_steps)
            cum_area = np.concatenate((np.array([0.0]), np.cumsum(trap_steps)))
            total = float(cum_area[-1]) if len(cum_area) else 0.0  # noqa: MI001
            if total > 1e-12:
                alpha = np.clip(cum_area / total, 0.0, 1.0)
            y_base = (1.0 - alpha) * y_pre + alpha * y_post

        return BaselineCurve(
            values=np.asarray(y_base, dtype=float),
            expr=baseline_temp(x_seg, y_base),
        )

    if baselinetype == STEPPED_TYPE:
        # Уравнение (5a) и рис. 8 Richardson & Charsley (1998): ступенчатая экстраполяция ABCD
        y_pre = y1 + b1 * (x_seg - x1)
        y_post = y3 + b3 * (x_seg - x3)
        slope_chord = (y3 - y1) / (x3 - x1) if abs(x3 - x1) > 1e-12 else 0.0
        y_chord = y1 + slope_chord * (x_seg - x1)
        step_idx = int(np.argmax(np.abs(y_seg - y_chord))) if len(x_seg) > 0 else 0
        x_step = float(x_seg[step_idx]) if len(x_seg) > 0 else 0.5 * (x1 + x3)
        y_step_base = np.where(x_seg <= x_step, y_pre, y_post)
        return BaselineCurve(
            values=np.asarray(y_step_base, dtype=float),
            expr=baseline_temp(x_seg, y_step_base),
        )

    raise ValueError(f"Неизвестный тип базовой линии: {baselinetype}")


def calc_peakonset(
    t1: float,
    t2: float,
    data_t: np.ndarray,
    data_dta: np.ndarray,
    data_ddta: np.ndarray,
    expr_baseline: Callable[[float | np.ndarray], float | np.ndarray],
    is_onset: bool,
    peak_exo: int,
) -> OnsetIndices:
    i1 = find_nearest(data_t, t1)
    i2 = find_nearest(data_t, t2)
    if i1 > i2:
        i1, i2 = i2, i1
    if i1 == i2:
        i2 = min(len(data_t), i1 + 1)

    slice_ddta = data_ddta[i1:i2]
    x_increasing = (
        float(data_t[-1]) >= float(data_t[0])  # noqa: MI001
        if len(data_t) >= 2
        else True
    )
    same_sign = (
        (bool(is_onset) == bool(peak_exo))
        if x_increasing
        else (bool(is_onset) != bool(peak_exo))
    )
    bt = float(slice_ddta.max()) if same_sign else np_min_wo_infnan(slice_ddta)
    rel_idx = int(np.argmin(np.abs(slice_ddta - bt)))
    ci = i1 + rel_idx
    xt = float(data_t[ci])
    yt = float(data_dta[ci])
    at = yt - bt * xt

    tangent_vals = at + bt * data_t
    base_vals = np.asarray(expr_baseline(data_t), dtype=float)
    bi = int(np.argmin(np.abs(tangent_vals - base_vals)))
    return OnsetIndices(tangent_idx=ci, baseline_idx=bi)
