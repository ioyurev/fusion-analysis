from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui

from fusion_analysis.helpers import (
    centered_moving_average,
    compute_padded_limits,
    find_nearest,
    make_peakbaseline,
)
from fusion_analysis.measurement_data import display_channel_name, raw_key_for
from fusion_analysis.onset_math import OnsetMethod, compute_robust_onset
from fusion_analysis.peak_metrics import format_peak_quantity
from fusion_analysis.plot_items import to_qcolor

if TYPE_CHECKING:
    from fusion_analysis.peak_items import Peak
    from fusion_analysis.plotter import Plotter
    from fusion_analysis.segment import CurveSegment


def autoscale_plotter(plotter: Plotter) -> None:
    autoscale_xaxis(plotter)
    autoscale_vb(plotter, plotter.main_vb)
    for ax, vb in plotter.extra_axes.values():
        if ax.isVisible():
            autoscale_vb(plotter, vb)
    plotter._update_exo_pos()  # noqa: SLF001


def autoscale_vb(plotter: Plotter, target_vb: pg.ViewBox) -> None:
    visible_lines = [
        c_seg
        for seg in plotter.segments_dta
        for c_seg in seg.curves.values()
        if c_seg.get_visible() and c_seg.vb is target_vb
    ]
    limits = compute_padded_limits(
        [line.get_ydata() for line in visible_lines], pad_fraction=0.05
    )
    if limits is not None:
        target_vb.setYRange(limits[0], limits[1], padding=0.0)  # noqa: MI001


def autoscale_xaxis(plotter: Plotter) -> None:
    if not plotter.segments_dta:
        return
    x_arrays = [
        c_seg.get_xdata()
        for seg in plotter.segments_dta
        for c_seg in seg.curves.values()
        if c_seg.get_visible()
    ]
    limits = compute_padded_limits(x_arrays, pad_fraction=0.03)
    if limits is not None:
        plotter.main_vb.setXRange(limits[0], limits[1], padding=0.0)  # noqa: MI001


def update_plotter_axes(plotter: Plotter) -> None:
    xaxis = plotter.getCurrentXaxis()
    yaxis = plotter.current_yaxis
    plotter.set_xlabel(xaxis)
    y_disp = display_channel_name(yaxis)
    y_unit = plotter.get_units(yaxis) if yaxis in plotter.units else ""
    plotter.main_plot.setLabel(
        "left",
        f"{y_disp}, {y_unit}" if y_unit else y_disp,
        color="#0284C7",
    )
    for segment in plotter.segments_dta:
        segment.set_axes(xaxis=xaxis, yaxis=yaxis)
        plotter._reattach_segment_curves(segment)  # noqa: SLF001
    sync_aux_axes_visibility(plotter)
    plotter._sync_aux_viewboxes()  # noqa: SLF001
    autoscale_plotter(plotter)


def add_derivative_for_channel(
    plotter: Plotter, source_col: str, order: int = 1
) -> str:
    xaxis = plotter.getCurrentXaxis() or "Time"
    plotter.deriv_channel = source_col
    col_name = (
        f"d({source_col})/d({xaxis})" if order == 1 else f"d²({source_col})/d({xaxis})²"
    )
    for seg in plotter.segments_dta:
        d_curve = seg.add_or_update_derivative_curve(source_col, xaxis, order=order)
        d_curve.detach_all()
        d_curve.attach_to(plotter.target_vb_for_curve(d_curve))
        if d_curve not in plotter.items:
            plotter.items.append(d_curve)
    sync_aux_axes_visibility(plotter)
    plotter._sync_aux_viewboxes()  # noqa: SLF001
    autoscale_plotter(plotter)
    return col_name


def remove_derivative_channel(plotter: Plotter, col_name: str) -> None:
    for seg in plotter.segments_dta:
        c_seg = seg.curves.pop(col_name, None)
        if c_seg is not None:
            c_seg.detach_all()
            if c_seg in plotter.items:
                plotter.items.remove(c_seg)
        seg.df.pop(col_name, None)
        seg.df.pop(raw_key_for(col_name), None)
    sync_aux_axes_visibility(plotter)
    autoscale_plotter(plotter)


def show_smoothing_ghost(plotter: Plotter, channel: str) -> None:
    clear_smoothing_ghost(plotter)
    rk = raw_key_for(channel)
    xaxis = plotter.getCurrentXaxis() or "Time"
    for seg in plotter.segments_dta:
        c_seg = seg.curves.get(channel)
        if c_seg is None or not c_seg.get_visible():
            continue
        raw_arr = seg.df.get(rk, seg.df.get(channel))
        if raw_arr is None or xaxis not in seg.df:
            continue
        target_vb = c_seg.vb or plotter.main_vb
        col = to_qcolor(c_seg.get_color())
        col.setAlpha(75)
        ghost = pg.PlotCurveItem(
            np.asarray(seg.df[xaxis], dtype=float),
            np.asarray(raw_arr, dtype=float),
            pen=pg.mkPen(col, width=1.2),
        )
        target_vb.addItem(ghost)
        plotter.ghost_lines.append((target_vb, ghost))


def clear_smoothing_ghost(plotter: Plotter) -> None:
    for vb, ghost in plotter.ghost_lines:
        vb.removeItem(ghost)
    plotter.ghost_lines.clear()


def apply_live_smoothing(plotter: Plotter, channel: str, window_spin: int) -> None:
    plotter.smoothing_windows[channel] = int(window_spin)
    win_pts = max(1, 10 * int(window_spin)) if int(window_spin) > 1 else 1
    rk = raw_key_for(channel)
    xaxis = plotter.getCurrentXaxis() or "Time"
    for seg in plotter.segments_dta:
        raw_arr = seg.df.get(rk, seg.df.get(channel))
        if raw_arr is not None:
            if rk not in seg.df:
                seg.df[rk] = np.asarray(raw_arr, dtype=float).copy()
            seg.df[channel] = (
                centered_moving_average(seg.df[rk], win_pts)
                if win_pts > 1
                else seg.df[rk].copy()
            )
        if channel in seg.curves:
            seg.curves[channel].sync_curve_axes(xaxis)
        for d_col in seg.recompute_dependent_derivatives(channel, xaxis):
            d_curve = seg.curves[d_col]
            if d_curve.vb is None:
                d_curve.attach_to(plotter.target_vb_for_curve(d_curve))
    show_smoothing_ghost(plotter, channel)
    autoscale_plotter(plotter)


def sync_plot_legend(plotter: Plotter) -> None:
    """Пересобирает компактную легенду (одна запись на видимый канал)."""
    legend = plotter.legend
    if legend is None:
        return
    legend.clear()
    seen: set[str] = set()
    for seg in plotter.segments_dta:
        for ch_name, c_seg in seg.curves.items():
            if c_seg.get_visible() and ch_name not in seen:
                seen.add(ch_name)
                legend.addItem(c_seg.curve, display_channel_name(ch_name))


def apply_data_spotlight(plotter: Plotter, active_channel: str | None) -> None:
    """Приглушает невыбранные кривые и правые оси для фокусного чтения."""
    for seg in plotter.segments_dta:
        for ch_name, c_seg in seg.curves.items():
            c_seg.set_dimmed(active_channel is not None and ch_name != active_channel)
    is_dark = (
        QtGui.QGuiApplication.styleHints().colorScheme() == QtCore.Qt.ColorScheme.Dark
    )
    base_fg = QtGui.QColor("#CBD5E1" if is_dark else "#1E293B")
    for ch_name, (ax, _vb) in plotter.extra_axes.items():
        if not ax.isVisible():
            continue
        fg = QtGui.QColor(base_fg)
        if active_channel is not None and ch_name != active_channel:
            fg.setAlpha(95)
        ax.setPen(fg)
        ax.setTextPen(fg)


def clear_preview_artists(plotter: Plotter) -> None:
    """Удаляет временные графические элементы превью Peak/Onset с полотна."""
    for entry in list(plotter.preview_artists.values()):
        vb = entry.get("vb")
        for item in entry.get("items", []):
            if vb is not None:
                vb.removeItem(item)
    plotter.preview_artists.clear()


def render_peak_preview(
    plotter: Plotter,
    curve: CurveSegment,
    t1: float,
    t2: float,
    baseline_type: int,
) -> str:
    """Рисует временную базовую линию и заливку пика, возвращая текстовую сводку."""
    clear_preview_artists(plotter)
    xaxis = plotter.getCurrentXaxis() or "Time"
    seg_x = curve.get_xdata()
    i1 = find_nearest(seg_x, t1)
    i2 = find_nearest(seg_x, t2)
    if i1 > i2:
        i1, i2 = i2, i1
    if i2 - i1 < 2:
        return "Превью: выберите интервал (≥ 3 точек)"

    y_col = curve.channel_name
    t_arr = curve.df["Time"]
    y_arr = curve.df[y_col]
    x_disp = curve.df[xaxis][i1 : i2 + 1]
    y_seg = y_arr[i1 : i2 + 1]
    base_res = make_peakbaseline(
        baselinetype=baseline_type,
        i1=i1,
        i2=i2,
        xdata=t_arr.tolist(),
        ydata=y_arr.tolist(),
    )
    y_top_vis = y_seg - curve.dy
    y_base_vis = base_res.values - curve.dy

    vb = curve.vb or plotter.main_vb
    top_c = pg.PlotCurveItem(x_disp, y_top_vis, pen=pg.mkPen("#F59E0B", width=1.6))
    base_c = pg.PlotCurveItem(
        x_disp,
        y_base_vis,
        pen=pg.mkPen("#F59E0B", width=1.8, style=QtCore.Qt.PenStyle.DashLine),
    )
    fill = pg.FillBetweenItem(top_c, base_c, brush=pg.mkBrush(245, 158, 11, 55))
    for item in (fill, base_c, top_c):
        vb.addItem(item)
    plotter.preview_artists["peak"] = {"vb": vb, "items": [fill, base_c, top_c]}

    signed_int = float(np.trapezoid(y_seg - base_res.values, t_arr[i1 : i2 + 1]))
    dev = np.abs(y_seg - base_res.values)
    pk_i = int(np.argmax(dev))
    temp_pk = float(curve.df[curve.temp_axis][i1 + pk_i])
    sign_f = 1 if (signed_int >= 0.0) == bool(plotter.measurement_exo) else -1
    y_u = plotter.get_units(y_col) if y_col in plotter.units else ""
    qty = format_peak_quantity(signed_int, y_u, sign_f, mass_mg=plotter.sample_mass_mg)
    t_u = plotter.get_units(curve.temp_axis)
    return f"Превью: Площадь {str(qty).replace(' / ', '/')} | Tp = {temp_pk:.1f} {t_u}".strip()


def render_onset_preview(
    plotter: Plotter,
    peak: Peak,
    t1: float,
    t2: float,
    is_onset: bool,
    method: OnsetMethod,
    window_pts: int,
) -> str:
    """Рисует временную касательную/излом и маркер пересечения, возвращая сводку."""
    clear_preview_artists(plotter)
    xaxis = plotter.getCurrentXaxis() or "Time"
    baseline_expr = (
        peak.baseline_time_expr if xaxis == "Time" else peak.baseline_temp_expr
    )
    res = compute_robust_onset(
        x1=t1,
        x2=t2,
        data_x=peak.df[xaxis],
        data_y=peak.df["DTA"],
        expr_baseline=baseline_expr,
        is_onset=is_onset,
        peak_exo=peak.peak_exo,
        method=method,
        window_pts=window_pts,
    )
    vb = peak.vb or plotter.main_vb
    items_out: list[object] = []
    tan_line = pg.PlotCurveItem(
        np.array([res.x_onset, res.x_tangent], dtype=float),
        np.array(
            [res.y_onset - peak.y_shift, res.y_tangent - peak.y_shift], dtype=float
        ),
        pen=pg.mkPen("#10B981", width=2.2),
    )
    vb.addItem(tan_line)
    items_out.append(tan_line)

    if res.base_seg_x is not None and res.base_seg_y is not None:
        base_fit = pg.PlotCurveItem(
            np.array(res.base_seg_x, dtype=float),
            np.array(
                [
                    res.base_seg_y[0] - peak.y_shift,  # noqa: MI001
                    res.base_seg_y[1] - peak.y_shift,  # noqa: MI001
                ],
                dtype=float,
            ),
            pen=pg.mkPen("#10B981", width=1.4, style=QtCore.Qt.PenStyle.DashLine),
        )
        vb.addItem(base_fit)
        items_out.append(base_fit)

    dot = pg.ScatterPlotItem(
        [res.x_onset],
        [res.y_onset - peak.y_shift],
        size=9,
        brush=pg.mkBrush("#10B981"),
        pen=pg.mkPen("#FFFFFF", width=1.2),
    )
    vb.addItem(dot)
    items_out.append(dot)
    plotter.preview_artists["onset"] = {"vb": vb, "items": items_out}

    kind = "Начало" if is_onset else "Конец"
    unit = plotter.get_units(xaxis)
    unc_s = (
        f" ± {res.uncertainty_x:.2f}"
        if res.uncertainty_x is not None and res.uncertainty_x > 0.0
        else ""
    )
    return f"Превью ({kind}): {res.x_onset:.2f}{unc_s} {unit}".strip()


def ensure_channel_axis(
    plotter: Plotter, channel_name: str, color_hex: str = "#64748B"
) -> tuple[pg.AxisItem, pg.ViewBox]:
    disp_name = display_channel_name(channel_name)
    u_s = plotter.get_units(channel_name)
    lbl = f"{disp_name}, {u_s}" if u_s else disp_name
    if channel_name in plotter.extra_axes:
        ax, vb = plotter.extra_axes[channel_name]  # noqa: PU001
        ax.setLabel(lbl, color=color_hex)
        return ax, vb

    ax = pg.AxisItem("right")
    vb = pg.ViewBox()
    plotter.main_plot.layout.addItem(ax, 2, plotter.next_axis_col)
    plotter.next_axis_col += 1
    plotter.main_plot.scene().addItem(vb)
    ax.linkToView(vb)
    vb.setXLink(plotter.main_vb)
    is_dark = (
        QtGui.QGuiApplication.styleHints().colorScheme() == QtCore.Qt.ColorScheme.Dark
    )
    fg_hex = "#CBD5E1" if is_dark else "#1E293B"
    ax.setPen(fg_hex)
    ax.setTextPen(fg_hex)
    ax.setLabel(lbl, color=color_hex)
    vb.setGeometry(plotter.main_vb.sceneBoundingRect())
    plotter.extra_axes[channel_name] = (ax, vb)
    return ax, vb


def apply_plotter_color_scheme(plotter: Plotter, scheme: QtCore.Qt.ColorScheme) -> None:
    is_dark = scheme == QtCore.Qt.ColorScheme.Dark
    bg_hex = "#0F172A" if is_dark else "#FFFFFF"
    fg_hex = "#CBD5E1" if is_dark else "#1E293B"
    plotter.canvas.setBackground(bg_hex)
    for ax_name in ("bottom", "left"):
        ax = plotter.main_plot.getAxis(ax_name)
        ax.setPen(fg_hex)
        ax.setTextPen(fg_hex)
    for extra_ax, _ in plotter.extra_axes.values():
        extra_ax.setPen(fg_hex)
        extra_ax.setTextPen(fg_hex)
    plotter.exo_text.setColor(fg_hex)


def sync_aux_axes_visibility(plotter: Plotter) -> None:
    xaxis = plotter.getCurrentXaxis()
    for ch_name, (ax, vb) in list(plotter.extra_axes.items()):
        if ch_name in (plotter.current_yaxis, xaxis):
            ax.setVisible(False)
            vb.setVisible(False)
            continue
        vis_curves = [
            seg.curves[ch_name]
            for seg in plotter.segments_dta
            if ch_name in seg.curves and seg.curves[ch_name].get_visible()
        ]
        has_vis = len(vis_curves) > 0
        ax.setVisible(has_vis)
        vb.setVisible(has_vis)
        if vis_curves:
            disp = display_channel_name(ch_name)
            u_s = plotter.get_units(ch_name)
            lbl = f"{disp}, {u_s}" if u_s else disp
            ax.setLabel(lbl, color=vis_curves[0].get_color())  # noqa: MI001
    sync_plot_legend(plotter)
