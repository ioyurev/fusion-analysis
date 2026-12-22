from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

import numpy as np

from fusion_analysis.helpers import find_nearest

if TYPE_CHECKING:
    from collections.abc import Callable


class OnsetMethod(StrEnum):
    SAVGOL = "savgol"
    LINEAR_FRONT = "linear_front"
    SEGMENTED = "segmented"


ONSET_METHOD_LABELS: dict[OnsetMethod, str] = {
    OnsetMethod.SAVGOL: "Касательная (Савицкий–Голей)",
    OnsetMethod.LINEAR_FRONT: "Линейный фронт (МНК)",
    OnsetMethod.SEGMENTED: "Излом база–фронт (регрессия)",
}


@dataclass(frozen=True)
class OnsetComputationResult:
    """Результат расчёта характеристической точки Onset/End с субпиксельной точностью."""

    x_onset: float
    y_onset: float
    x_tangent: float
    y_tangent: float
    slope: float
    tangent_idx: int
    baseline_idx: int
    uncertainty_x: float | None = None
    base_seg_x: tuple[float, float] | None = None
    base_seg_y: tuple[float, float] | None = None


def _local_poly_first_derivative(
    xs: np.ndarray,
    ys: np.ndarray,
    window_pts: int,
) -> np.ndarray:
    """Вычисляет локальную производную Савицкого–Голея (степень 2) на произвольной сетке X."""
    n = len(xs)
    if n < 3:
        return np.zeros(n, dtype=float)
    w = (
        min(n if n % 2 == 1 else n - 1, max(7, min(41, (n // 4) | 1)))
        if window_pts <= 0
        else max(5, min(n, int(window_pts)))
    )
    if w % 2 == 0:
        w = max(5, w - 1 if w == n else w + 1)
    half = w // 2
    deriv = np.zeros(n, dtype=float)
    for k in range(n):
        lo = max(0, min(n - w, k - half))
        hi = min(n, lo + w)
        u = xs[lo:hi] - xs[k]
        scale = float(np.max(np.abs(u)))
        if scale < 1e-12:
            continue
        un = u / scale
        design = np.column_stack((np.ones_like(un), un, un * un))
        coeffs, *_ = np.linalg.lstsq(design, ys[lo:hi], rcond=None)
        deriv[k] = float(coeffs[1]) / scale  # noqa: MI001
    sigma = max(1.0, w / 8.0)
    k_half = min(n - 1, math.ceil(2.5 * sigma))
    if k_half >= 1:
        grid = np.arange(-k_half, k_half + 1, dtype=float)
        kernel = np.exp(-0.5 * (grid / sigma) ** 2)
        kernel /= float(np.sum(kernel))
        padded = np.pad(deriv, (k_half, k_half), mode="edge")
        return np.asarray(np.convolve(padded, kernel, mode="valid"), dtype=float)
    return deriv


def _intersect_line_with_baseline(
    slope: float,
    intercept: float,
    data_x: np.ndarray,
    expr_baseline: Callable[[float | np.ndarray], float | np.ndarray],
    x_ref: float,
) -> tuple[float, float]:
    """Находит ближайшее к x_ref субпиксельное пересечение прямой с базовой линией."""
    base_vals = np.asarray(expr_baseline(data_x), dtype=float)
    line_vals = intercept + slope * data_x
    diff = line_vals - base_vals

    candidates: list[float] = []
    for k in range(len(data_x) - 1):
        d0 = float(diff[k])
        d1 = float(diff[k + 1])
        if d0 == 0.0:
            candidates.append(float(data_x[k]))
        elif d0 * d1 < 0.0:
            frac = abs(d0) / (abs(d0) + abs(d1))
            candidates.append(
                float(data_x[k]) + frac * (float(data_x[k + 1]) - float(data_x[k]))
            )
    if candidates:
        x_best = min(candidates, key=lambda xc: abs(xc - x_ref))
        return x_best, float(intercept + slope * x_best)

    near_i = int(np.argmin(np.abs(diff)))
    x_near = float(data_x[near_i])
    return x_near, float(intercept + slope * x_near)


def _compute_savgol_onset(
    xs: np.ndarray,
    ys: np.ndarray,
    data_x: np.ndarray,
    expr_baseline: Callable[[float | np.ndarray], float | np.ndarray],
    *,
    want_positive: bool,
    window_pts: int,
) -> OnsetComputationResult:
    deriv = _local_poly_first_derivative(xs, ys, window_pts=window_pts)
    k_infl = int(np.argmax(deriv) if want_positive else np.argmin(deriv))
    n = len(xs)
    w_eff = max(5, min(n, window_pts)) if window_pts > 0 else max(5, min(21, n // 3))
    radius = max(2, min(n // 2, w_eff // 3))
    lo = max(0, k_infl - radius)
    hi = min(n, k_infl + radius + 1)
    if hi - lo < 2 or float(np.ptp(xs[lo:hi])) < 1e-12:
        slope = float(deriv[k_infl])
        intercept = float(ys[k_infl]) - slope * float(xs[k_infl])
    else:
        slope, intercept = np.polyfit(xs[lo:hi], ys[lo:hi], 1)  # noqa: PU001
    x_tan = float(xs[k_infl])
    y_tan = float(intercept + slope * x_tan)
    x_on, y_on = _intersect_line_with_baseline(  # noqa: PU001
        float(slope), float(intercept), data_x, expr_baseline, x_tan
    )
    return OnsetComputationResult(
        x_onset=x_on,
        y_onset=y_on,
        x_tangent=x_tan,
        y_tangent=y_tan,
        slope=float(slope),
        tangent_idx=find_nearest(data_x, x_tan),
        baseline_idx=find_nearest(data_x, x_on),
    )


def _compute_linear_front_onset(
    xs: np.ndarray,
    ys: np.ndarray,
    data_x: np.ndarray,
    expr_baseline: Callable[[float | np.ndarray], float | np.ndarray],
    *,
    is_onset: bool,
) -> OnsetComputationResult:
    if float(np.ptp(xs)) < 1e-12:
        x_tan = float(xs[0])  # noqa: MI001
        y_tan = float(ys[0])  # noqa: MI001
        return OnsetComputationResult(
            x_onset=x_tan,
            y_onset=y_tan,
            x_tangent=x_tan,
            y_tangent=y_tan,
            slope=0.0,
            tangent_idx=find_nearest(data_x, x_tan),
            baseline_idx=find_nearest(data_x, x_tan),
        )
    slope, intercept = np.polyfit(xs, ys, 1)  # noqa: PU001
    first_x, *_, last_x = xs
    x_tan = float(last_x if is_onset else first_x)
    y_tan = float(intercept + slope * x_tan)
    x_on, y_on = _intersect_line_with_baseline(  # noqa: PU001
        float(slope), float(intercept), data_x, expr_baseline, x_tan
    )
    return OnsetComputationResult(
        x_onset=x_on,
        y_onset=y_on,
        x_tangent=x_tan,
        y_tangent=y_tan,
        slope=float(slope),
        tangent_idx=find_nearest(data_x, x_tan),
        baseline_idx=find_nearest(data_x, x_on),
    )


@dataclass(frozen=True)
class _BreakpointFit:
    rss: float
    intercept: float
    slope_left: float
    slope_delta: float


def _solve_breakpoint_rss(
    xs_s: np.ndarray, ys_s: np.ndarray, psi: float
) -> _BreakpointFit:
    hinge = np.maximum(0.0, xs_s - psi)
    design = np.column_stack((np.ones_like(xs_s), xs_s, hinge))
    coeffs, *_ = np.linalg.lstsq(design, ys_s, rcond=None)
    pred = design @ coeffs
    rss = float(np.sum((ys_s - pred) ** 2))
    c0, c1, c2 = (float(coeffs[0]), float(coeffs[1]), float(coeffs[2]))  # noqa: MI001
    return _BreakpointFit(rss=rss, intercept=c0, slope_left=c1, slope_delta=c2)


def _compute_segmented_onset(
    xs: np.ndarray,
    ys: np.ndarray,
    data_x: np.ndarray,
    *,
    x_increasing: bool,
    is_onset: bool,
) -> OnsetComputationResult:
    """Сегментированная регрессия (Pilgrim 2021, ур. 1-2; CI по Muggeo 2017, ур. 3)."""
    order = np.argsort(xs)
    xs_s = xs[order]
    ys_s = ys[order]
    n = len(xs_s)
    if n < 6 or float(np.ptp(xs_s)) < 1e-12:
        return _compute_linear_front_onset(
            xs, ys, data_x, lambda x: np.zeros_like(x, dtype=float), is_onset=is_onset
        )

    x_lo = float(xs_s[1])  # noqa: MI001
    x_hi = float(xs_s[-2])  # noqa: MI001
    span = float(xs_s[-1] - xs_s[0])  # noqa: MI001
    grid = np.linspace(
        float(xs_s[0]) + 0.12 * span,  # noqa: MI001
        float(xs_s[-1]) - 0.12 * span,  # noqa: MI001
        41,
    )
    best = _BreakpointFit(rss=math.inf, intercept=0.0, slope_left=0.0, slope_delta=0.0)
    best_psi = float(grid[len(grid) // 2])
    for psi_cand in grid:
        fit = _solve_breakpoint_rss(xs_s, ys_s, float(psi_cand))
        if fit.rss < best.rss:
            best = fit
            best_psi = float(psi_cand)

    psi_cur = best_psi
    for _ in range(10):
        hinge = np.maximum(0.0, xs_s - psi_cur)
        step_ind = np.where(xs_s > psi_cur, -1.0, 0.0)
        design = np.column_stack((np.ones_like(xs_s), xs_s, hinge, step_ind))
        coeffs, *_ = np.linalg.lstsq(design, ys_s, rcond=None)
        beta_step = float(coeffs[2])  # noqa: MI001
        gamma_step = float(coeffs[3])  # noqa: MI001
        if abs(beta_step) < 1e-12:
            break
        psi_next = float(np.clip(psi_cur + gamma_step / beta_step, x_lo, x_hi))
        fit_n = _solve_breakpoint_rss(xs_s, ys_s, psi_next)
        if fit_n.rss < best.rss:
            best = fit_n
            best_psi = psi_next
        if abs(psi_next - psi_cur) < 1e-7 * span:
            break
        psi_cur = psi_next

    sigma2 = best.rss / max(1, n - 4)
    y_var = max(1e-12, float(np.var(ys_s)))
    if sigma2 <= 1e-20 * y_var:
        unc_x = 0.0
    else:
        t_crit = 1.96 + 2.4 / max(2, n - 4)
        delta_rss = (t_crit**2) * sigma2
        local_grid = np.linspace(
            max(x_lo, best_psi - 0.15 * span),
            min(x_hi, best_psi + 0.15 * span),
            81,
        )
        ci_grid = np.unique(
            np.concatenate(
                (np.linspace(x_lo, x_hi, 81), local_grid, np.array([best_psi]))
            )
        )
        valid_psi = [
            float(p)
            for p in ci_grid
            if _solve_breakpoint_rss(xs_s, ys_s, float(p)).rss - best.rss <= delta_rss
        ]
        unc_x = 0.5 * (max(valid_psi) - min(valid_psi)) if len(valid_psi) >= 2 else 0.0

    y_psi = best.intercept + best.slope_left * best_psi
    front_on_right = bool(is_onset) == bool(x_increasing)
    if front_on_right:
        x_base_far = float(xs_s[0])  # noqa: MI001
        x_front_far = float(xs_s[-1])  # noqa: MI001
        slope_front = best.slope_left + best.slope_delta
        y_base_far = best.intercept + best.slope_left * x_base_far
        y_front_far = y_psi + slope_front * (x_front_far - best_psi)
    else:
        x_base_far = float(xs_s[-1])  # noqa: MI001
        x_front_far = float(xs_s[0])  # noqa: MI001
        slope_front = best.slope_left
        y_base_far = y_psi + (best.slope_left + best.slope_delta) * (
            x_base_far - best_psi
        )
        y_front_far = best.intercept + best.slope_left * x_front_far

    return OnsetComputationResult(
        x_onset=best_psi,
        y_onset=y_psi,
        x_tangent=x_front_far,
        y_tangent=y_front_far,
        slope=slope_front,
        tangent_idx=find_nearest(data_x, x_front_far),
        baseline_idx=find_nearest(data_x, best_psi),
        uncertainty_x=unc_x,
        base_seg_x=(x_base_far, best_psi),
        base_seg_y=(y_base_far, y_psi),
    )


def compute_robust_onset(
    x1: float,
    x2: float,
    data_x: np.ndarray,
    data_y: np.ndarray,
    expr_baseline: Callable[[float | np.ndarray], float | np.ndarray],
    is_onset: bool,
    peak_exo: int,
    method: OnsetMethod = OnsetMethod.SAVGOL,
    window_pts: int = 0,
) -> OnsetComputationResult:
    """Единая точка расчёта характеристических точек начала/конца пика тремя методами."""
    x_arr = np.asarray(data_x, dtype=float)
    y_arr = np.asarray(data_y, dtype=float)
    if len(x_arr) < 3:
        raise ValueError("Для расчёта начала/конца пика требуется не менее 3 точек")

    i1 = find_nearest(x_arr, x1)
    i2 = find_nearest(x_arr, x2)
    if i1 > i2:
        i1, i2 = i2, i1
    if i2 - i1 < 2:
        i1 = max(0, i1 - 1)
        i2 = min(len(x_arr) - 1, i2 + 1)
    xs = x_arr[i1 : i2 + 1]
    ys = y_arr[i1 : i2 + 1]
    first_dx, *_, last_dx = x_arr
    x_increasing = float(last_dx) >= float(first_dx)
    want_positive = (
        (bool(is_onset) == bool(peak_exo))
        if x_increasing
        else (bool(is_onset) != bool(peak_exo))
    )

    if method is OnsetMethod.LINEAR_FRONT:
        return _compute_linear_front_onset(
            xs, ys, x_arr, expr_baseline, is_onset=is_onset
        )
    if method is OnsetMethod.SEGMENTED:
        return _compute_segmented_onset(
            xs, ys, x_arr, x_increasing=x_increasing, is_onset=is_onset
        )
    return _compute_savgol_onset(
        xs,
        ys,
        x_arr,
        expr_baseline,
        want_positive=want_positive,
        window_pts=window_pts,
    )
