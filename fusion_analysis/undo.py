from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from fusion_analysis.measurement_data import (
    classify_segment_thermal_type,
    display_channel_name,
    raw_key_for,
)
from fusion_analysis.plot_canvas import (
    get_combobox_channel_key,
    set_combobox_channel_key,
)

if TYPE_CHECKING:
    from fusion_analysis.main_window import MainWindow


@dataclass(frozen=True)
class AnalysisSnapshot:
    """Неизменяемый снимок состояния анализа для Undo/Redo."""

    analysis_state: dict[str, Any]
    smoothing_windows: dict[str, int]
    computed_derivatives: list[dict[str, Any]]


class AnalysisUndoStack:
    """Ограниченный стек снимков Undo/Redo для операций вкладки анализа."""

    def __init__(self, max_depth: int = 50) -> None:
        self._max_depth = max(1, int(max_depth))
        self._undo: list[AnalysisSnapshot] = []
        self._redo: list[AnalysisSnapshot] = []

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def push_before_change(self, snapshot: AnalysisSnapshot) -> None:
        self._undo.append(snapshot)
        if len(self._undo) > self._max_depth:
            self._undo.pop(0)  # noqa: MI001
        self._redo.clear()

    def undo(self, current: AnalysisSnapshot) -> AnalysisSnapshot | None:
        if not self._undo:
            return None
        prev = self._undo.pop()
        self._redo.append(current)
        return prev

    def redo(self, current: AnalysisSnapshot) -> AnalysisSnapshot | None:
        if not self._redo:
            return None
        nxt = self._redo.pop()
        self._undo.append(current)
        return nxt

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()


def _derivative_col_name(spec: dict[str, Any]) -> str:
    y_col = str(spec.get("y_col", ""))
    x_col = str(spec.get("x_col", ""))
    order = int(spec.get("order", 1))
    return f"d({y_col})/d({x_col})" if order == 1 else f"d²({y_col})/d({x_col})²"


def capture_snapshot(win: MainWindow) -> AnalysisSnapshot:
    state = copy.deepcopy(win.plotter.export_analysis_state())
    derivs = copy.deepcopy(
        list(win.measurement_data.analysis_state.get("computed_derivatives", []))
    )
    return AnalysisSnapshot(
        analysis_state=state,
        smoothing_windows=dict(win.measurement_data.smoothing_windows),
        computed_derivatives=derivs,
    )


def apply_snapshot(win: MainWindow, snapshot: AnalysisSnapshot) -> None:
    m_data = win.measurement_data
    m_data.smoothing_windows = dict(snapshot.smoothing_windows)
    m_data.analysis_state["computed_derivatives"] = copy.deepcopy(
        snapshot.computed_derivatives
    )

    desired_derivs = {_derivative_col_name(s) for s in snapshot.computed_derivatives}
    for ch in list(m_data.available_channels):
        if ch.startswith(("d(", "d²(")) and ch not in desired_derivs:
            m_data.available_channels.remove(ch)
            m_data.units.pop(ch, None)
            for seg_tbl in m_data.segments:
                seg_tbl.pop(ch, None)
                seg_tbl.pop(raw_key_for(ch), None)

    for ch in list(m_data.available_channels):
        if not ch.startswith(("d(", "d²(")):
            m_data.apply_channel_smoothing(ch, snapshot.smoothing_windows.get(ch, 1))

    for spec in snapshot.computed_derivatives:
        y_col = str(spec.get("y_col", ""))
        x_col = str(spec.get("x_col", ""))
        order = int(spec.get("order", 1))
        if y_col and x_col:
            d_col = m_data.compute_derivative_channel(y_col, x_col, order=order)
            win_val = snapshot.smoothing_windows.get(d_col, 1)
            if win_val > 1:
                m_data.apply_channel_smoothing(d_col, win_val)

    current_x = get_combobox_channel_key(win.combobox_xaxis) or "Time"
    target_x = (
        current_x
        if (current_x == "Time" or current_x in m_data.available_channels)
        else "Time"
    )
    win.combobox_xaxis.blockSignals(True)
    win.combobox_xaxis.clear()
    seen: set[str] = set()
    for ch_name in ("Time", *m_data.available_channels):
        if ch_name not in seen:
            seen.add(ch_name)
            win.combobox_xaxis.addItem(display_channel_name(ch_name), ch_name)
    set_combobox_channel_key(win.combobox_xaxis, target_x)
    win.combobox_xaxis.blockSignals(False)
    win.update_selector_labels(target_x)

    temp_axis = "Temp." if m_data.has_tempdata else "EMF"
    primary_y = (
        "DTA" if "DTA" in m_data.available_channels else m_data.available_channels[0]  # noqa: MI001
    )
    win.plotter.on_close()
    win.plotter.smoothing_windows = dict(snapshot.smoothing_windows)
    win.plotter.deriv_channel = str(
        snapshot.analysis_state.get("deriv_channel", primary_y)
    )
    win.plotter.units = m_data.units
    win.plotter.measurement_exo = m_data.exo
    win.plotter.sample_mass_mg = m_data.info.get("sample_mass_mg")

    artists = []
    for index, df in enumerate(m_data.segments):
        t_type, _ = classify_segment_thermal_type(df[temp_axis])  # noqa: PU001
        artists.append(
            win.plotter.addSegment(
                df=df, index=index, thermal_type=t_type, temp_axis=temp_axis
            )
        )
    win.treewidget_paused = True
    win.treewidget_segments.clear()
    win.treewidget_handler.init(artists, has_massdata=m_data.has_massdata)
    win.treewidget_paused = False

    win.plotter.plot(
        target_x,
        primary_y,
        has_massdata=m_data.has_massdata,
        has_tempdata=m_data.has_tempdata,
    )
    if "DTA" in m_data.available_channels:
        win.plotter.set_exo()
    win.plotter.set_visible(True)
    win.plotter.restore_analysis_state(snapshot.analysis_state)
    win.refresh_segments_tree()
    win.sync_toolbar_enabled()
    win.sync_smoothed_to_record()
    win.set_dirty(True)
