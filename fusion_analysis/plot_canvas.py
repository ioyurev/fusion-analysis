from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import pyqtgraph as pg
from fusion_common import resolve_ui_icon
from loguru import logger as log
from PySide6 import QtCore, QtGui, QtWidgets

from .helpers import find_nearest
from .measurement_data import display_channel_name
from .onset_item import OnsetLine
from .onset_math import OnsetMethod
from .peak_items import Peak
from .plot_items import MyAnn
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
        self._on_changed = on_changed
        self.limit_x1 = min(float(limit_x1), float(limit_x2))
        self.limit_x2 = max(float(limit_x1), float(limit_x2))
        clamped = max(self.limit_x1, min(self.limit_x2, float(x)))
        self.line = pg.InfiniteLine(
            pos=clamped,
            angle=90,
            movable=True,
            bounds=(self.limit_x1, self.limit_x2),
            pen=pg.mkPen("#0284C7", width=1.8),
            hoverPen=pg.mkPen("#EF4444", width=2.4),
        )
        self.line.sigPositionChanged.connect(self._on_line_dragged)
        self.vb.addItem(self.line)
        prev_blocked = self.spinbox.blockSignals(True)
        try:
            self.spinbox.setRange(self.limit_x1, self.limit_x2)
            self.spinbox.setValue(clamped, block_signal=True)
        finally:
            self.spinbox.blockSignals(prev_blocked)
        self.spinbox.selector = self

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


def build_plotter_toolbar(plotter: Plotter) -> QtWidgets.QWidget:
    bar = QtWidgets.QWidget()
    row = QtWidgets.QHBoxLayout(bar)
    row.setContentsMargins(0, 2, 0, 2)
    st = QtWidgets.QStyle.StandardPixmap
    ti = QtGui.QIcon.ThemeIcon
    btn_home = QtWidgets.QPushButton(
        resolve_ui_icon(ti.ZoomFitBest, st.SP_DialogResetButton),
        "Автомасштаб",
    )
    btn_save = QtWidgets.QPushButton(
        resolve_ui_icon(ti.DocumentSaveAs, st.SP_DialogSaveButton),
        "Сохранить PNG",
    )
    btn_home.clicked.connect(lambda: plotter.autoscale())
    btn_save.clicked.connect(plotter._export_png_dialog)  # noqa: SLF001
    row.addWidget(btn_home)
    row.addWidget(btn_save)
    row.addStretch()
    plotter.lbl_coords = QtWidgets.QLabel("Курсор: —")
    plotter.lbl_coords.setStyleSheet("font-family: Consolas, monospace;")
    row.addWidget(plotter.lbl_coords)
    return bar


def handle_mouse_moved(plotter: Plotter, scene_pos: QtCore.QPointF) -> None:
    if not plotter.main_vb.sceneBoundingRect().contains(scene_pos):
        return
    xaxis = (
        plotter.getCurrentXaxis() if hasattr(plotter, "combobox_xaxis") else "Time"
    ) or "Time"
    x_u = plotter.get_units(xaxis)
    p_main = plotter.main_vb.mapSceneToView(scene_pos)
    parts = [f"{display_channel_name(xaxis)}={p_main.x():.2f} {x_u}".strip()]
    if plotter.segments_dta:
        y_u = plotter.get_units(plotter.current_yaxis)
        y_lbl = display_channel_name(plotter.current_yaxis)
        parts.append(f"{y_lbl}={p_main.y():.3f} {y_u}".strip())
        for ch_name, (ax, vb) in plotter.extra_axes.items():
            if ax.isVisible():
                pt = vb.mapSceneToView(scene_pos)
                u_s = plotter.get_units(ch_name)
                parts.append(
                    f"{display_channel_name(ch_name)}={pt.y():.3f} {u_s}".strip()
                )
    plotter.lbl_coords.setText(" | ".join(parts))
