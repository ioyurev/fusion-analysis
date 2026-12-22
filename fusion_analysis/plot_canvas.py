from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import pyqtgraph as pg
from loguru import logger as log
from PySide6 import QtCore, QtGui, QtWidgets

from .helpers import (
    find_nearest,
    format_peak_quantity,
    make_peakbaseline,
)
from .measurement_data import display_channel_name
from .onset_math import OnsetMethod, compute_robust_onset
from .peak_items import MyAnn, OnsetLine, Peak
from .segment import CurveSegment

if TYPE_CHECKING:
    from collections.abc import Callable

    from .custom_widgets import MySpinBox
    from .plotter import Plotter


def get_combobox_channel_key(combobox: QtWidgets.QComboBox) -> str:
    """Читает внутренний ключ канала из userData комбобокса."""
    data = combobox.currentData()
    if isinstance(data, str) and data:
        return data
    return combobox.currentText()


def set_combobox_channel_key(combobox: QtWidgets.QComboBox, key: str) -> None:
    """Выбирает элемент комбобокса по внутреннему ключу канала в userData."""
    idx = combobox.findData(key)
    if idx >= 0:
        combobox.setCurrentIndex(idx)
    else:
        combobox.setCurrentText(key)


@dataclass(frozen=True)
class PlotterControls:
    """Набор связанных с плоттером виджетов главного окна."""

    spinbox_t: MySpinBox
    spinbox_T1: MySpinBox
    spinbox_T2: MySpinBox
    spinbox_onsettool_T1: MySpinBox
    spinbox_onsettool_T2: MySpinBox
    combobox_xaxis: QtWidgets.QComboBox
    combobox_baselinetype: QtWidgets.QComboBox


class Selector:
    """Вертикальная линия-селектор на базе pg.InfiniteLine с синхронизацией со спинбоксом."""

    def __init__(
        self,
        vb: pg.ViewBox,
        x: float,
        spinbox: MySpinBox,
        limit_x1: float,
        limit_x2: float,
        on_changed: Callable[[], None] | None = None,
    ) -> None:
        self.vb = vb
        self.spinbox = spinbox
        self.spinbox.selector = self
        self._on_changed = on_changed
        self.limit_x1 = min(float(limit_x1), float(limit_x2))
        self.limit_x2 = max(float(limit_x1), float(limit_x2))
        self.spinbox.setRange(self.limit_x1, self.limit_x2)
        self.spinbox.setValue(float(x), block_signal=True)
        self.line = pg.InfiniteLine(
            pos=float(x),
            angle=90,
            movable=True,
            bounds=(self.limit_x1, self.limit_x2),
            pen=pg.mkPen("#0284C7", width=1.8),
            hoverPen=pg.mkPen("#EF4444", width=2.4),
        )
        self.line.sigPositionChanged.connect(self._on_line_dragged)
        self.vb.addItem(self.line)

    def _on_line_dragged(self) -> None:
        self.spinbox.setValue(float(self.line.value()), block_signal=True)
        if self._on_changed is not None:
            self._on_changed()

    def setPickEffect(self, _active: bool) -> None:
        pass

    def set_x(self, x: float, update_spinbox_value: bool = True) -> None:
        clamped = max(self.limit_x1, min(self.limit_x2, float(x)))
        self.line.blockSignals(True)
        self.line.setValue(clamped)
        self.line.blockSignals(False)
        if update_spinbox_value:
            self.spinbox.setValue(clamped, block_signal=True)

    def get_xdata(self) -> np.ndarray:
        v = float(self.line.value())
        return np.array([v, v], dtype=float)

    def remove(self) -> None:
        self.vb.removeItem(self.line)

    def hit_test(self, _scene_pos: QtCore.QPointF) -> bool:
        return False


PickedArtist = CurveSegment | Peak | OnsetLine | MyAnn | Selector


class PlotCanvas(pg.PlotWidget):
    """Виджет графика PyQtGraph с поддержкой кликов, сдвига кривой и перетаскивания подписей."""

    def __init__(self, plotter: Plotter) -> None:
        super().__init__()
        self._plotter = plotter
        self.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.NoContextMenu)

    def draw(self) -> None:
        self.viewport().update()

    def mousePressEvent(self, ev: QtGui.QMouseEvent) -> None:
        scene_pos = self.mapToScene(ev.position().toPoint())
        if (
            self._plotter.shift_mode_curve is not None
            and ev.button() == QtCore.Qt.MouseButton.LeftButton
        ):
            vb = self._plotter.shift_mode_curve.vb or self._plotter.main_vb
            self._plotter.shift_drag_start_y = float(vb.mapSceneToView(scene_pos).y())
            self._plotter.shift_drag_start_offset = (
                self._plotter.shift_mode_curve.y_offset
            )
            ev.accept()
            return
        global_pos = self.mapToGlobal(ev.position().toPoint())
        if self._plotter.handle_mouse_press(scene_pos, global_pos, ev.button()):
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev: QtGui.QMouseEvent) -> None:
        if (
            ev.buttons() & QtCore.Qt.MouseButton.LeftButton
            and self._plotter.shift_mode_curve is not None
            and self._plotter.shift_drag_start_y is not None
        ):
            scene_pos = self.mapToScene(ev.position().toPoint())
            vb = self._plotter.shift_mode_curve.vb or self._plotter.main_vb
            new_offset = self._plotter.shift_drag_start_offset + (
                float(vb.mapSceneToView(scene_pos).y())
                - self._plotter.shift_drag_start_y
            )
            self._plotter.shift_mode_curve.set_y_shift(new_offset)
            self._plotter.signal_shift_changed.emit(new_offset)
            ev.accept()
            return
        if ev.buttons() & QtCore.Qt.MouseButton.LeftButton and isinstance(
            self._plotter.holding_item, MyAnn
        ):
            scene_pos = self.mapToScene(ev.position().toPoint())
            vb = self._plotter.holding_item.vb or self._plotter.main_vb
            pt = vb.mapSceneToView(scene_pos)
            self._plotter.holding_item.set_position((pt.x(), pt.y()))
            ev.accept()
            return
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev: QtGui.QMouseEvent) -> None:
        self._plotter.holding_item = None
        self._plotter.shift_drag_start_y = None
        super().mouseReleaseEvent(ev)


def spawn_split_selector(
    plotter: Plotter, t: float, limit_x1: float, limit_x2: float
) -> Selector:
    selector = Selector(
        vb=plotter.main_vb,
        x=t,
        limit_x1=limit_x1,
        limit_x2=limit_x2,
        spinbox=plotter.spinbox_t,
    )
    plotter.items.append(selector)
    return selector


def splittool_start(plotter: Plotter) -> None:
    segment = plotter.picked_segment
    if segment is None:
        return
    xdata = segment.get_xdata()
    vr = plotter.main_vb.viewRect()
    ax_i1 = find_nearest(xdata, vr.left())
    ax_i2 = find_nearest(xdata, vr.right())
    lo_i, hi_i = min(ax_i1, ax_i2), max(ax_i1, ax_i2)
    i = lo_i + max(0, (hi_i - lo_i) // 2)
    plotter.selectMode = 1
    plotter.selector_split = spawn_split_selector(
        plotter, t=float(xdata[i]), limit_x1=segment.xmin, limit_x2=segment.xmax
    )


def splittool_done(plotter: Plotter, apply: bool) -> None:
    plotter.spinbox_t.selector = None
    sel = plotter.selector_split
    if sel is not None:
        sel.remove()
        if sel in plotter.items:
            plotter.items.remove(sel)
        plotter.selector_split = None
    if apply:
        plotter.apply_split()


def spawn_selectors(plotter: Plotter, t1: float, t2: float, select_mode: int) -> None:
    plotter.selectMode = select_mode
    if select_mode == 0:
        curve = plotter.picked_curve or plotter.picked_segment
        if curve is None:
            raise RuntimeError("No picked curve")
        limit_x1, limit_x2 = curve.xmin, curve.xmax
        spinbox1, spinbox2 = plotter.spinbox_T1, plotter.spinbox_T2
        target_vb = curve.vb or plotter.main_vb
    else:
        xaxis = plotter.getCurrentXaxis()
        if plotter.picked_peak is None:
            raise ValueError("No picked peak")
        first_v, *_, last_v = plotter.picked_peak.df_baseline[xaxis]
        limit_x1 = float(min(first_v, last_v))
        limit_x2 = float(max(first_v, last_v))
        spinbox1 = plotter.spinbox_onsettool_T1
        spinbox2 = plotter.spinbox_onsettool_T2
        target_vb = plotter.picked_peak.vb or plotter.main_vb

    def _notify_preview() -> None:
        if plotter.preview_callback is not None:
            plotter.preview_callback()

    plotter.selector1 = Selector(
        vb=target_vb,
        x=t1,
        limit_x1=limit_x1,
        limit_x2=limit_x2,
        spinbox=spinbox1,
        on_changed=_notify_preview,
    )
    plotter.selector2 = Selector(
        vb=target_vb,
        x=t2,
        limit_x1=limit_x1,
        limit_x2=limit_x2,
        spinbox=spinbox2,
        on_changed=_notify_preview,
    )
    plotter.items.append(plotter.selector1)
    plotter.items.append(plotter.selector2)


def despawn_selectors(plotter: Plotter) -> None:
    for sel in (plotter.selector1, plotter.selector2):
        if sel is not None:
            sel.remove()
            if sel in plotter.items:
                plotter.items.remove(sel)
    plotter.selector1 = None
    plotter.selector2 = None


def onsettool_start(plotter: Plotter, is_onset: bool) -> None:
    plotter.is_onset = is_onset
    peak = plotter.picked_peak
    if peak is None:
        raise RuntimeError("Peak not picked")
    peak_xdata = peak.df_baseline[plotter.getCurrentXaxis()]
    first_x = float(peak_xdata[0])  # noqa: MI001
    last_x = float(peak_xdata[-1])  # noqa: MI001
    xc = float(peak_xdata[len(peak_xdata) // 2])
    t_lo, t_hi = (
        (min(first_x, xc), max(first_x, xc))
        if is_onset
        else (min(xc, last_x), max(xc, last_x))
    )
    spawn_selectors(plotter, t1=t_lo, t2=t_hi, select_mode=1)
    plotter.spinbox_onsettool_T1.setValue(t_lo)
    plotter.spinbox_onsettool_T2.setValue(t_hi)


def onsettool_done(
    plotter: Plotter,
    apply: bool,
    method: OnsetMethod | str = OnsetMethod.SAVGOL,
    window_pts: int = 0,
) -> None:
    if plotter.picked_peak is None:
        raise RuntimeError("Peak not picked")
    plotter.spinbox_onsettool_T1.selector = None
    plotter.spinbox_onsettool_T2.selector = None
    if apply:
        t1 = plotter.spinbox_onsettool_T1.value()
        t2 = plotter.spinbox_onsettool_T2.value()
        line = plotter.picked_peak.onset(
            t1=t1,
            t2=t2,
            is_onset=plotter.is_onset,
            method=method,
            window_pts=window_pts,
        )
        plotter.items.append(line)
        plotter.items.append(line.ann)
    despawn_selectors(plotter)


def peaktool_start(plotter: Plotter) -> None:
    curve = plotter.picked_curve or plotter.picked_segment
    if curve is None:
        return
    x1, x2 = curve.xmin, curve.xmax
    vr = (curve.vb or plotter.main_vb).viewRect()
    if vr.width() > 0:
        x1 = max(x1, vr.left())
        x2 = min(x2, vr.right())
    r = x2 - x1
    t1 = round(x1 + r / 3, 1)
    t2 = round(x1 + 2 * r / 3, 1)
    spawn_selectors(plotter, t1=t1, t2=t2, select_mode=0)
    plotter.spinbox_T1.setValue(t1)
    plotter.spinbox_T2.setValue(t2)


def peaktool_done(plotter: Plotter, apply: bool) -> None:
    if apply:
        curve = plotter.picked_curve or plotter.picked_segment
        if curve is None or plotter.selector1 is None or plotter.selector2 is None:
            raise RuntimeError("No picked curve or selectors")
        t1, *_ = plotter.selector1.get_xdata()
        t2, *_ = plotter.selector2.get_xdata()
        log.bind(channel=curve.channel_name, t1=float(t1), t2=float(t2)).info(
            "Adding peak on selected interval"
        )
        peak = curve.addPeak(
            t1=float(t1),
            t2=float(t2),
            baseline_type=plotter.combobox_baselinetype.currentIndex(),
        )
        plotter.items.append(peak)
        plotter.items.append(peak.ann)
    plotter.spinbox_T1.selector = None
    plotter.spinbox_T2.selector = None
    despawn_selectors(plotter)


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
