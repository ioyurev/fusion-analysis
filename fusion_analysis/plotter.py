from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
import pyqtgraph as pg
from fusion_common import resolve_ui_icon
from loguru import logger as log
from PySide6 import QtCore, QtGui, QtWidgets

from . import analysis_state as state_io
from . import plot_canvas as canvas_mod
from .helpers import centered_moving_average, compute_padded_limits
from .measurement_data import (
    SegmentTable,
    ThermalType,
    display_channel_name,
    raw_key_for,
)
from .peak_items import MyAnn, OnsetLine, Peak
from .plot_canvas import (
    PickedArtist,
    PlotCanvas,
    PlotterControls,
    Selector,
    get_combobox_channel_key,
)
from .plot_items import to_qcolor
from .segment import CurveSegment, SegmentDTA

if TYPE_CHECKING:
    from collections.abc import Callable

    from .config import PlotterSettings
    from .custom_widgets import MySpinBox
    from .onset_math import OnsetMethod


class Plotter(QtCore.QObject):
    measurement_exo: int = 1
    sample_mass_mg: float | None = None
    units: dict[str, Any]
    picked_item: PickedArtist | None = None
    picked_curve: CurveSegment | None = None
    picked_segment: SegmentDTA | None = None
    picked_peak: Peak | None = None
    holding_item: PickedArtist | None = None
    config: PlotterSettings | None = None
    signal_pick = QtCore.Signal(object)
    signal_cm = QtCore.Signal(tuple)
    signal_split = QtCore.Signal(tuple)
    signal_shift_changed = QtCore.Signal(float)
    signal_png_exported = QtCore.Signal(str)
    spinbox_T1: MySpinBox
    spinbox_T2: MySpinBox
    spinbox_onsettool_T1: MySpinBox
    spinbox_onsettool_T2: MySpinBox
    spinbox_t: MySpinBox
    combobox_xaxis: QtWidgets.QComboBox
    combobox_baselinetype: QtWidgets.QComboBox
    selectMode: int

    def __init__(
        self,
        parent: QtWidgets.QWidget,
        scale: float,
        controls: PlotterControls | None = None,
    ) -> None:
        super().__init__(parent)
        pg.setConfigOptions(antialias=True)
        self.scale = scale
        self.units = {}
        self.deriv_channel: str = "DTA"
        self.current_yaxis: str = "DTA"
        self.smoothing_windows: dict[str, int] = {}
        self.ghost_lines: list[tuple[pg.ViewBox, pg.PlotCurveItem]] = []
        self.extra_axes: dict[str, tuple[pg.AxisItem, pg.ViewBox]] = {}
        self._next_axis_col: int = 3
        self.shift_mode_curve: CurveSegment | None = None
        self.shift_drag_start_y: float | None = None
        self.shift_drag_start_offset: float = 0.0
        self.selector_split: Selector | None = None
        self.selector1: Selector | None = None
        self.selector2: Selector | None = None
        self.is_onset: bool = True
        self.last_png_dir: str = ""
        self.preview_callback: Callable[[], None] | None = None
        self.preview_artists: dict[str, dict[str, Any]] = {}
        if controls is not None:
            self.spinbox_t = controls.spinbox_t
            self.spinbox_T1 = controls.spinbox_T1
            self.spinbox_T2 = controls.spinbox_T2
            self.spinbox_onsettool_T1 = controls.spinbox_onsettool_T1
            self.spinbox_onsettool_T2 = controls.spinbox_onsettool_T2
            self.combobox_xaxis = controls.combobox_xaxis
            self.combobox_baselinetype = controls.combobox_baselinetype

        self.canvas = PlotCanvas(self)
        p_item = self.canvas.getPlotItem()
        if p_item is None:
            raise RuntimeError("PlotItem is missing")
        self.main_plot = p_item
        self.main_vb = self.main_plot.vb
        self.legend = self.main_plot.addLegend(offset=(10, 10))

        self.exo_text = pg.TextItem(text="", anchor=(0.0, 0.0))
        self.main_vb.addItem(self.exo_text, ignoreBounds=True)

        self.main_vb.sigResized.connect(self._sync_aux_viewboxes)
        self.main_vb.sigRangeChanged.connect(self._update_exo_pos)
        self.canvas.scene().sigMouseMoved.connect(self._on_mouse_moved)

        self.toolbar = self._build_toolbar()
        self.segments_dta: list[SegmentDTA] = []
        self.items: list[PickedArtist | None] = []

        style_hints = QtGui.QGuiApplication.styleHints()
        style_hints.colorSchemeChanged.connect(self._apply_color_scheme)
        self._apply_color_scheme(style_hints.colorScheme())
        self.set_visible(False)

    def _build_toolbar(self) -> QtWidgets.QWidget:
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
        btn_home.clicked.connect(lambda: self.autoscale())
        btn_save.clicked.connect(self._export_png_dialog)
        row.addWidget(btn_home)
        row.addWidget(btn_save)
        row.addStretch()
        self.lbl_coords = QtWidgets.QLabel("Курсор: —")
        self.lbl_coords.setStyleSheet("font-family: Consolas, monospace;")
        row.addWidget(self.lbl_coords)
        return bar

    def _on_mouse_moved(self, scene_pos: QtCore.QPointF) -> None:
        if not self.main_vb.sceneBoundingRect().contains(scene_pos):
            return
        xaxis = (
            self.getCurrentXaxis() if hasattr(self, "combobox_xaxis") else "Time"
        ) or "Time"
        x_u = self.get_units(xaxis)
        p_main = self.main_vb.mapSceneToView(scene_pos)
        parts = [f"{display_channel_name(xaxis)}={p_main.x():.2f} {x_u}".strip()]
        if self.segments_dta:
            y_u = self.get_units(self.current_yaxis)
            y_lbl = display_channel_name(self.current_yaxis)
            parts.append(f"{y_lbl}={p_main.y():.3f} {y_u}".strip())
            for ch_name, (ax, vb) in self.extra_axes.items():
                if ax.isVisible():
                    pt = vb.mapSceneToView(scene_pos)
                    u_s = self.get_units(ch_name)
                    parts.append(
                        f"{display_channel_name(ch_name)}={pt.y():.3f} {u_s}".strip()
                    )
        self.lbl_coords.setText(" | ".join(parts))

    def _ensure_channel_axis(
        self, channel_name: str, color_hex: str = "#64748B"
    ) -> tuple[pg.AxisItem, pg.ViewBox]:
        disp_name = display_channel_name(channel_name)
        u_s = self.get_units(channel_name)
        lbl = f"{disp_name}, {u_s}" if u_s else disp_name
        if channel_name in self.extra_axes:
            ax, vb = self.extra_axes[channel_name]  # noqa: PU001
            ax.setLabel(lbl, color=color_hex)
            return ax, vb

        ax = pg.AxisItem("right")
        vb = pg.ViewBox()
        self.main_plot.layout.addItem(ax, 2, self._next_axis_col)
        self._next_axis_col += 1
        self.main_plot.scene().addItem(vb)
        ax.linkToView(vb)
        vb.setXLink(self.main_vb)
        is_dark = (
            QtGui.QGuiApplication.styleHints().colorScheme()
            == QtCore.Qt.ColorScheme.Dark
        )
        fg_hex = "#CBD5E1" if is_dark else "#1E293B"
        ax.setPen(fg_hex)
        ax.setTextPen(fg_hex)
        ax.setLabel(lbl, color=color_hex)
        vb.setGeometry(self.main_vb.sceneBoundingRect())
        self.extra_axes[channel_name] = (ax, vb)
        return ax, vb

    def apply_antialias(self, enabled: bool) -> None:
        flag = bool(enabled)
        pg.setConfigOptions(antialias=flag)
        for seg in self.segments_dta:
            for c_seg in seg.curves.values():
                c_seg.curve.opts["antialias"] = flag
                c_seg.curve.update()

    def _export_png_dialog(self) -> None:
        default_p = f"{self.last_png_dir}/plot.png" if self.last_png_dir else "plot.png"
        fname, _ = QtWidgets.QFileDialog.getSaveFileName(  # noqa: PU001
            self.canvas, "Сохранить изображение графика", default_p, "PNG (*.png)"
        )
        if fname:
            self.canvas.grab().save(fname, "PNG")
            self.signal_png_exported.emit(fname)

    def _apply_color_scheme(self, scheme: QtCore.Qt.ColorScheme) -> None:
        is_dark = scheme == QtCore.Qt.ColorScheme.Dark
        bg_hex = "#0F172A" if is_dark else "#FFFFFF"
        fg_hex = "#CBD5E1" if is_dark else "#1E293B"
        self.canvas.setBackground(bg_hex)
        for ax_name in ("bottom", "left"):
            ax = self.main_plot.getAxis(ax_name)
            ax.setPen(fg_hex)
            ax.setTextPen(fg_hex)
        for extra_ax, _ in self.extra_axes.values():
            extra_ax.setPen(fg_hex)
            extra_ax.setTextPen(fg_hex)
        self.exo_text.setColor(fg_hex)

    def _sync_aux_viewboxes(self) -> None:
        rect = self.main_vb.sceneBoundingRect()
        for _, vb in self.extra_axes.values():
            vb.setGeometry(rect)
            vb.linkedViewChanged(self.main_vb, vb.XAxis)
        self._update_exo_pos()

    def _update_exo_pos(self) -> None:
        vr = self.main_vb.viewRect()
        self.exo_text.setPos(
            vr.left() + vr.width() * 0.015,
            vr.bottom() - vr.height() * 0.02,
        )

    def target_vb_for_curve(self, curve: CurveSegment) -> pg.ViewBox:
        ch = curve.channel_name
        if ch == self.current_yaxis:
            return self.main_vb
        _, vb = self._ensure_channel_axis(ch, color_hex=curve.get_color())  # noqa: PU001
        return vb

    def on_close(self) -> None:
        self.clear_smoothing_ghost(redraw=False)
        self.items.clear()
        self.picked_item = None
        self.picked_curve = None
        self.picked_segment = None
        self.picked_peak = None
        self.holding_item = None
        self.shift_mode_curve = None
        self.shift_drag_start_y = None
        self.preview_callback = None
        canvas_mod.clear_preview_artists(self)
        self.clear()
        self.remove_segments()
        for ax, vb in self.extra_axes.values():
            ax.setVisible(False)
            vb.setVisible(False)
        self.set_visible(False)

    def _unpick_all(self) -> None:
        if self.picked_item is not None:
            self.picked_item.setPickEffect(False)
        if self.picked_curve is not None:
            self.picked_curve.setPickEffect(False)
        if self.picked_peak is not None:
            self.picked_peak.setPickEffect(False)
        if self.picked_segment is not None:
            self.picked_segment.setPickEffect(False)
        for seg in self.segments_dta:
            for c_seg in seg.curves.values():
                c_seg.setPickEffect(False)
                for pk in c_seg.peaks:
                    pk.setPickEffect(False)

    def clear_selection(self) -> None:
        self._unpick_all()
        self.picked_item = None
        self.picked_curve = None
        self.picked_peak = None
        self.picked_segment = None
        canvas_mod.apply_data_spotlight(self, None)
        self.signal_pick.emit(None)

    def handle_mouse_press(
        self,
        scene_pos: QtCore.QPointF,
        global_pos: QtCore.QPoint,
        button: QtCore.Qt.MouseButton,
    ) -> bool:
        if button not in (
            QtCore.Qt.MouseButton.LeftButton,
            QtCore.Qt.MouseButton.RightButton,
        ):
            return False
        ordered_layers = (MyAnn, OnsetLine, Peak, CurveSegment)
        for layer_cls in ordered_layers:
            for candidate in reversed(self.items):
                if isinstance(candidate, layer_cls) and candidate.hit_test(scene_pos):
                    self._select_picked_item(
                        candidate,
                        global_pos,
                        is_right=(button == QtCore.Qt.MouseButton.RightButton),
                    )
                    self.holding_item = candidate
                    return True
        if button == QtCore.Qt.MouseButton.LeftButton and not any(
            isinstance(it, Selector) for it in self.items
        ):
            self.clear_selection()
        return False

    def select_curve_directly(self, curve: CurveSegment) -> None:
        self._unpick_all()
        self.picked_item = curve
        self.picked_curve = curve
        self.picked_segment = curve.parent_segment
        self.picked_peak = None
        curve.setPickEffect(True)
        canvas_mod.apply_data_spotlight(self, curve.channel_name)

    def select_peak_directly(self, peak: Peak) -> None:
        self._unpick_all()
        self.picked_item = peak
        self.picked_peak = peak
        self.picked_curve = peak.segment
        self.picked_segment = peak.segment.parent_segment
        peak.setPickEffect(True)
        canvas_mod.apply_data_spotlight(self, peak.segment.channel_name)

    def _select_picked_item(
        self,
        item: PickedArtist,
        global_pos: QtCore.QPoint,
        is_right: bool,
    ) -> None:
        self._unpick_all()
        self.picked_peak = None
        self.picked_curve = None
        self.picked_segment = None
        match item:
            case MyAnn():
                pass
            case CurveSegment():
                self.picked_curve = item
                self.picked_segment = item.parent_segment
                item.setPickEffect(True)
            case Peak():
                self.picked_peak = item
                self.picked_curve = item.segment
                self.picked_segment = item.segment.parent_segment
                item.setPickEffect(True)
        if is_right:
            target = item.parent if isinstance(item, MyAnn) else item
            self.signal_cm.emit((target, global_pos))
        active_ch = self.picked_curve.channel_name if self.picked_curve else None
        canvas_mod.apply_data_spotlight(self, active_ch)
        self.picked_item = item
        self.signal_pick.emit(item)

    def set_exo(self) -> None:
        arrow = "↑" if self.measurement_exo else "↓"
        self.exo_text.setText(f"exo{arrow}")
        self._update_exo_pos()

    def set_xlabel(self, xaxis: str) -> None:
        disp = display_channel_name(xaxis)
        unit = self.get_units(xaxis)
        self.main_plot.setLabel("bottom", f"{disp}, {unit}" if unit else disp)

    def get_units(self, axis: str) -> str:
        unit = str(self.units.get(axis, ""))
        return unit.replace(" ", "") if "/" in unit else unit

    def set_visible(self, visible: bool) -> None:
        self.canvas.setVisible(True)
        self.toolbar.setEnabled(visible)

    def autoscale(self, redraw: bool = True) -> None:
        _ = redraw
        self.autoscale_xaxis()
        self._autoscale_vb(self.main_vb)
        for ax, vb in self.extra_axes.values():
            if ax.isVisible():
                self._autoscale_vb(vb)
        self._update_exo_pos()

    def _autoscale_vb(self, target_vb: pg.ViewBox) -> None:
        visible_lines = [
            c_seg
            for seg in self.segments_dta
            for c_seg in seg.curves.values()
            if c_seg.get_visible() and c_seg.vb is target_vb
        ]
        y_arrays = [line.get_ydata() for line in visible_lines]
        limits = compute_padded_limits(y_arrays, pad_fraction=0.05)
        if limits is not None:
            target_vb.setYRange(limits[0], limits[1], padding=0.0)  # noqa: MI001

    def autoscale_xaxis(self) -> None:
        if not self.segments_dta:
            return
        x_arrays = [
            c_seg.get_xdata()
            for seg in self.segments_dta
            for c_seg in seg.curves.values()
            if c_seg.get_visible()
        ]
        limits = compute_padded_limits(x_arrays, pad_fraction=0.03)
        if limits is not None:
            self.main_vb.setXRange(limits[0], limits[1], padding=0.0)  # noqa: MI001

    def getCurrentXaxis(self) -> str:
        if hasattr(self, "combobox_xaxis"):
            return get_combobox_channel_key(self.combobox_xaxis)
        return "Time"

    def sync_aux_axes_visibility(self) -> None:
        xaxis = self.getCurrentXaxis()
        for ch_name, (ax, vb) in list(self.extra_axes.items()):
            if ch_name in (self.current_yaxis, xaxis):
                ax.setVisible(False)
                vb.setVisible(False)
                continue
            vis_curves = [
                seg.curves[ch_name]
                for seg in self.segments_dta
                if ch_name in seg.curves and seg.curves[ch_name].get_visible()
            ]
            has_vis = len(vis_curves) > 0
            ax.setVisible(has_vis)
            vb.setVisible(has_vis)
            if vis_curves:
                disp = display_channel_name(ch_name)
                u_s = self.get_units(ch_name)
                lbl = f"{disp}, {u_s}" if u_s else disp
                ax.setLabel(lbl, color=vis_curves[0].get_color())  # noqa: MI001
        canvas_mod.sync_plot_legend(self)

    def _reattach_segment_curves(self, seg: SegmentDTA) -> None:
        for c_seg in seg.curves.values():
            c_seg.detach_all()
            vb = self.target_vb_for_curve(c_seg)
            c_seg.attach_to(vb)
            for pk in c_seg.peaks:
                pk.attach_to(vb)
                for ol in pk.onset_lines:
                    ol.attach_to(vb)
            if c_seg not in self.items:
                self.items.append(c_seg)

    def updateAxes(self) -> None:
        xaxis = self.getCurrentXaxis()
        yaxis = self.current_yaxis
        self.set_xlabel(xaxis)
        y_disp = display_channel_name(yaxis)
        y_unit = self.get_units(yaxis) if yaxis in self.units else ""
        self.main_plot.setLabel(
            "left",
            f"{y_disp}, {y_unit}" if y_unit else y_disp,
            color="#0284C7",
        )
        for segment in self.segments_dta:
            segment.set_axes(xaxis=xaxis, yaxis=yaxis)
            self._reattach_segment_curves(segment)
        self.sync_aux_axes_visibility()
        self._sync_aux_viewboxes()
        self.autoscale()

    def add_derivative_for_channel(
        self,
        source_col: str,
        order: int = 1,
    ) -> str:
        xaxis = self.getCurrentXaxis() or "Time"
        self.deriv_channel = source_col
        col_name = (
            f"d({source_col})/d({xaxis})"
            if order == 1
            else f"d²({source_col})/d({xaxis})²"
        )
        for seg in self.segments_dta:
            d_curve = seg.add_or_update_derivative_curve(source_col, xaxis, order=order)
            d_curve.detach_all()
            vb = self.target_vb_for_curve(d_curve)
            d_curve.attach_to(vb)
            if d_curve not in self.items:
                self.items.append(d_curve)
        self.sync_aux_axes_visibility()
        self._sync_aux_viewboxes()
        self.autoscale()
        return col_name

    def remove_derivative_channel(self, col_name: str) -> None:
        for seg in self.segments_dta:
            c_seg = seg.curves.pop(col_name, None)
            if c_seg is not None:
                c_seg.detach_all()
                if c_seg in self.items:
                    self.items.remove(c_seg)
            seg.df.pop(col_name, None)
            seg.df.pop(raw_key_for(col_name), None)
        self.sync_aux_axes_visibility()
        self.autoscale()

    def show_smoothing_ghost(self, channel: str) -> None:
        self.clear_smoothing_ghost(redraw=False)
        rk = raw_key_for(channel)
        xaxis = self.getCurrentXaxis() or "Time"
        for seg in self.segments_dta:
            c_seg = seg.curves.get(channel)
            if c_seg is None or not c_seg.get_visible():
                continue
            raw_arr = seg.df.get(rk, seg.df.get(channel))
            if raw_arr is None or xaxis not in seg.df:
                continue
            x_arr = np.asarray(seg.df[xaxis], dtype=float)
            y_raw = np.asarray(raw_arr, dtype=float)
            target_vb = c_seg.vb or self.main_vb
            col = to_qcolor(c_seg.get_color())
            col.setAlpha(75)
            ghost = pg.PlotCurveItem(x_arr, y_raw, pen=pg.mkPen(col, width=1.2))
            target_vb.addItem(ghost)
            self.ghost_lines.append((target_vb, ghost))

    def clear_smoothing_ghost(self, redraw: bool = True) -> None:
        _ = redraw
        for vb, ghost in self.ghost_lines:
            vb.removeItem(ghost)
        self.ghost_lines.clear()

    def apply_live_smoothing(self, channel: str, window_spin: int) -> None:
        self.smoothing_windows[channel] = int(window_spin)
        win_pts = max(1, 10 * int(window_spin)) if int(window_spin) > 1 else 1
        rk = raw_key_for(channel)
        xaxis = self.getCurrentXaxis() or "Time"
        for seg in self.segments_dta:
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
            updated_derivs = seg.recompute_dependent_derivatives(channel, xaxis)
            for d_col in updated_derivs:
                d_curve = seg.curves[d_col]
                if d_curve.vb is None:
                    d_curve.attach_to(self.target_vb_for_curve(d_curve))
        self.show_smoothing_ghost(channel)
        self.autoscale()

    def remove_segments(self) -> None:
        self.segments_dta.clear()

    def plot(
        self,
        xaxis: str,
        yaxis: str,
        has_massdata: bool = True,
        has_tempdata: bool = True,
    ) -> None:
        _ = (has_massdata, has_tempdata)
        self.current_yaxis = yaxis
        self.clear()
        for segment in self.segments_dta:
            segment.set_axes(xaxis=xaxis, yaxis=yaxis)
            self._reattach_segment_curves(segment)

        self.set_xlabel(xaxis)
        y_disp = display_channel_name(yaxis)
        y_unit = self.get_units(yaxis)
        self.main_plot.setLabel(
            "left",
            f"{y_disp}, {y_unit}" if y_unit else y_disp,
            color="#0284C7",
        )
        if self.config is not None:
            self.apply_antialias(self.config.antialias)
        self.sync_aux_axes_visibility()
        self._sync_aux_viewboxes()
        self.autoscale()

    def on_remove(self) -> None:
        self.picked_peak = None
        self.picked_curve = None
        self.picked_segment = None
        self.sync_aux_axes_visibility()
        self.signal_pick.emit(None)

    def resolve_segment_color(self, thermal_type: Any) -> Any:
        if self.config is not None and self.config.autocolor:
            if thermal_type == ThermalType.HEAT:
                return tuple(self.config.default_heat_color)
            if thermal_type == ThermalType.COOL:
                return tuple(self.config.default_cool_color)
        return "#0284C7"

    def addSegment(
        self,
        df: SegmentTable,
        index: int,
        thermal_type: Any,
        temp_axis: str,
    ) -> SegmentDTA:
        segment = SegmentDTA(
            df=df,
            plotter=self,
            index=index,
            thermal_type=thermal_type,
            color=self.resolve_segment_color(thermal_type),
            temp_axis=temp_axis,
        )
        self.segments_dta.append(segment)
        for c_seg in segment.curves.values():
            self.items.append(c_seg)
        return segment

    def clear(self) -> None:
        for seg in self.segments_dta:
            for c_seg in seg.curves.values():
                c_seg.detach_all()
        self.exo_text.setText("")

    def gridSetVisible(self, visible: bool) -> None:
        self.main_plot.showGrid(x=visible, y=visible, alpha=0.3)

    def spawn_split_selector(
        self, t: float, limit_x1: float, limit_x2: float
    ) -> Selector:
        return canvas_mod.spawn_split_selector(self, t, limit_x1, limit_x2)

    def splittool_start(self) -> None:
        canvas_mod.splittool_start(self)

    def splittool_done(self, apply: bool) -> None:
        canvas_mod.splittool_done(self, apply=apply)

    def apply_split(self) -> None:
        if self.picked_segment is None:
            raise ValueError("picked_segment is None")
        x = self.spinbox_t.value()
        log.bind(segment_index=self.picked_segment.index, x=x).info("Splitting segment")
        segment1, segment2 = self.picked_segment.split(x=x)  # noqa: PU001
        start_i = self.picked_segment.index
        for i in range(start_i + 1, len(self.segments_dta)):
            self.segments_dta[i].index += 1
        for old_c in list(self.picked_segment.curves.values()):
            if old_c in self.items:
                self.items.remove(old_c)
        self.picked_segment.remove()
        for seg_new in (segment1, segment2):
            self._reattach_segment_curves(seg_new)
        self.segments_dta[start_i] = segment2
        self.segments_dta.insert(start_i, segment1)
        self.sync_aux_axes_visibility()
        self.signal_split.emit((segment1, segment2, start_i))

    def onsettool_done(
        self,
        apply: bool,
        method: OnsetMethod | str = "savgol",
        window_pts: int = 0,
    ) -> None:
        canvas_mod.onsettool_done(
            self, apply=apply, method=method, window_pts=window_pts
        )

    def onsettool_start(self, is_onset: bool) -> None:
        canvas_mod.onsettool_start(self, is_onset=is_onset)

    def peaktool_start(self) -> None:
        canvas_mod.peaktool_start(self)

    def spawn_selectors(self, t1: float, t2: float, selectMode: int) -> None:
        canvas_mod.spawn_selectors(self, t1, t2, select_mode=selectMode)

    def despawn_selectors(self) -> None:
        canvas_mod.despawn_selectors(self)

    def peaktool_done(self, apply: bool) -> None:
        canvas_mod.peaktool_done(self, apply=apply)

    def export_analysis_state(self) -> dict[str, Any]:
        return state_io.export_analysis_state(self)

    def restore_analysis_state(self, state: dict[str, Any]) -> list[str]:
        return state_io.restore_analysis_state(self, state)
