from __future__ import annotations

from typing import TYPE_CHECKING

from loguru import logger as log
from PySide6 import QtWidgets

from fusion_analysis import plot_canvas as canvas_mod
from fusion_analysis import undo
from fusion_analysis.custom_widgets import layoutSetEnabled
from fusion_analysis.helpers import warning_message
from fusion_analysis.measurement_data import display_channel_name
from fusion_analysis.onset_math import OnsetMethod
from fusion_analysis.peak_items import OnsetLine, Peak
from fusion_analysis.plot_canvas import (
    get_combobox_channel_key,
    set_combobox_channel_key,
)
from fusion_analysis.segment import CurveSegment

if TYPE_CHECKING:
    from fusion_analysis.main_window import MainWindow


def k_to_window_points(k_val: int) -> int:
    """Переводит коэффициент окна sглаживания k из .fusa в число отсчётов."""
    return 0 if int(k_val) <= 1 else 10 * int(k_val)


def window_points_to_k(points: int) -> int:
    """Переводит ширину окна сглаживания в отсчётах в коэффициент k для .fusa."""
    pts = int(points)
    return 1 if pts <= 10 else max(2, round(pts / 10))


def sync_toolbar_enabled(win: MainWindow) -> None:
    has_curve = win.measurement_is_opened and (
        win.plotter.picked_curve is not None or win.plotter.picked_segment is not None
    )
    has_peak = win.measurement_is_opened and isinstance(win.plotter.picked_item, Peak)
    curve_tip = (
        ""
        if has_curve
        else " (сначала выберите кривую на графике или в списке сегментов)"
    )
    peak_tip = "" if has_peak else " (сначала выберите пик)"
    win.btn_shiftsegment.setToolTip(f"Перемещение кривой по оси Y{curve_tip}")
    win.btn_split.setToolTip(f"Разделить сегмент на два{curve_tip}")
    win.btn_peaktool.setToolTip(f"Выделение пика{curve_tip}")
    win.btn_smoothtool.setToolTip(f"Сглаживание выбранной кривой{curve_tip}")
    win.btn_derivtool.setToolTip(
        f"Построение 1-й и 2-й производной выбранной кривой{curve_tip}"
    )
    win.btn_onsettool.setToolTip(f"Найти начало пика{peak_tip}")
    win.btn_endtool.setToolTip(f"Найти конец пика{peak_tip}")
    for btn in (
        win.btn_peaktool,
        win.btn_shiftsegment,
        win.btn_split,
        win.btn_smoothtool,
        win.btn_derivtool,
    ):
        btn.setEnabled(has_curve)
    win.btn_onsettool.setEnabled(has_peak)
    win.btn_endtool.setEnabled(has_peak)


def set_toolbar_mode(win: MainWindow, tool_active: bool) -> None:
    layoutSetEnabled(win.leftpanel, not tool_active)
    if tool_active:
        for btn in (
            win.btn_shiftsegment,
            win.btn_split,
            win.btn_peaktool,
            win.btn_onsettool,
            win.btn_endtool,
            win.btn_smoothtool,
            win.btn_derivtool,
        ):
            btn.setEnabled(False)
    else:
        sync_toolbar_enabled(win)


def cancel_active_tool(win: MainWindow) -> None:
    if win.mode_tabs.currentIndex() != 0 or not win.tab_widget.isVisible():
        return
    idx = win.tab_widget.currentIndex()
    if idx == 0:
        win.on_click_peaktool_done(apply=False)
    elif idx == 1:
        win.on_click_onsettool_done(apply=False)
    elif idx == 2:
        win.on_click_splittool_done(apply=False)
    elif idx == 3:
        win.on_click_smoothtool_done(apply=False)
    elif idx == 4:
        win.on_click_derivtool_done(apply=False)
    elif idx == 5:
        win.on_click_shifttool_done(apply=False)


def delete_selected_item(win: MainWindow) -> None:
    if (
        win.mode_tabs.currentIndex() != 0
        or not win.measurement_is_opened
        or win.tab_widget.isVisible()
    ):
        return
    focused = win.focusWidget()
    if isinstance(
        focused,
        (
            QtWidgets.QAbstractSpinBox,
            QtWidgets.QLineEdit,
            QtWidgets.QTextEdit,
            QtWidgets.QPlainTextEdit,
        ),
    ):
        return
    item = win.plotter.picked_item
    if isinstance(item, (Peak, OnsetLine)) or (
        isinstance(item, CurveSegment) and item.is_derivative
    ):
        win.push_undo_snapshot()
        item.remove(redraw=True)
        win.on_object_removed()


def start_smooth_tool(win: MainWindow) -> None:
    curve = win.plotter.picked_curve or win.plotter.picked_segment
    if not win.measurement_is_opened or curve is None:
        warning_message("Выделите кривую на графике или в списке сегментов.")
        return
    win.active_smooth_ch = curve.channel_name
    win.pending_snapshot = undo.capture_snapshot(win)
    win.lbl_smooth_target.setText(
        f"<b>Кривая:</b> {display_channel_name(win.active_smooth_ch)}"
    )
    win.smooth_backup = dict(win.measurement_data.smoothing_windows)
    init_win = int(win.measurement_data.smoothing_windows.get(win.active_smooth_ch, 1))
    win.spinbox_smooth_win.blockSignals(True)
    win.spinbox_smooth_win.setValue(k_to_window_points(init_win))
    win.spinbox_smooth_win.blockSignals(False)
    win.plotter.show_smoothing_ghost(win.active_smooth_ch)
    win.tab_widget.setVisible(True)
    win.tab_widget.setCurrentIndex(3)
    set_toolbar_mode(win, True)


def on_smooth_win_changed(win: MainWindow, win_val: int) -> None:
    if not win.measurement_is_opened or not win.active_smooth_ch:
        return
    ch = win.active_smooth_ch
    k_val = window_points_to_k(win_val)
    win.measurement_data.apply_channel_smoothing(ch, k_val)
    win.plotter.apply_live_smoothing(ch, k_val)


def finish_smooth_tool(win: MainWindow, apply: bool) -> None:
    if not apply and win.active_smooth_ch:
        ch = win.active_smooth_ch
        prev_w = int(win.smooth_backup.get(ch, 1))
        win.measurement_data.apply_channel_smoothing(ch, prev_w)
        win.plotter.apply_live_smoothing(ch, prev_w)
    elif apply:
        if win.pending_snapshot is not None:
            win.undo_stack.push_before_change(win.pending_snapshot)
            win.sync_undo_actions()
        win.sync_smoothed_to_record()
        win.set_dirty(True)
        log.bind(
            channel=win.active_smooth_ch,
            window=int(win.spinbox_smooth_win.value()),
            smoothing_windows=dict(win.measurement_data.smoothing_windows),
        ).info("Applied channel smoothing")
    win.pending_snapshot = None
    win.plotter.clear_smoothing_ghost()
    win.tab_widget.setVisible(False)
    set_toolbar_mode(win, False)


def update_deriv_preview(win: MainWindow) -> None:
    if not win.measurement_is_opened or not win.active_deriv_ch:
        return
    if win.preview_deriv_col and win.preview_deriv_col not in win.preexisting_derivs:
        win.plotter.remove_derivative_channel(win.preview_deriv_col)
        win.preview_deriv_col = ""
    order = 2 if win.combobox_derivative_order.currentIndex() == 1 else 1
    win.preview_deriv_col = win.plotter.add_derivative_for_channel(
        win.active_deriv_ch, order=order
    )


def on_deriv_order_preview_changed(win: MainWindow) -> None:
    if win.tab_widget.isVisible() and win.tab_widget.currentIndex() == 4:
        update_deriv_preview(win)


def start_deriv_tool(win: MainWindow) -> None:
    curve = win.plotter.picked_curve or win.plotter.picked_segment
    if not win.measurement_is_opened or curve is None:
        warning_message("Выделите исходную кривую для расчёта производной.")
        return
    win.active_deriv_ch = curve.channel_name
    win.pending_snapshot = undo.capture_snapshot(win)
    win.preexisting_derivs = (
        set(win.plotter.segments_dta[0].curves.keys())  # noqa: MI001
        if win.plotter.segments_dta
        else set()
    )
    win.preview_deriv_col = ""
    win.lbl_deriv_target.setText(
        f"<b>Исходная кривая:</b> {display_channel_name(win.active_deriv_ch)}"
    )
    win.tab_widget.setVisible(True)
    win.tab_widget.setCurrentIndex(4)
    set_toolbar_mode(win, True)
    update_deriv_preview(win)


def finish_deriv_tool(win: MainWindow, apply: bool) -> None:
    if apply and win.active_deriv_ch:
        if win.pending_snapshot is not None:
            win.undo_stack.push_before_change(win.pending_snapshot)
            win.sync_undo_actions()
        x_col = get_combobox_channel_key(win.combobox_xaxis) or "Time"
        order = 2 if win.combobox_derivative_order.currentIndex() == 1 else 1
        d_col = win.measurement_data.compute_derivative_channel(
            y_col=win.active_deriv_ch, x_col=x_col, order=order
        )
        win.plotter.add_derivative_for_channel(win.active_deriv_ch, order=order)
        win.refresh_segments_tree()
        win.set_dirty(True)
        log.bind(
            source_channel=win.active_deriv_ch,
            x_axis=x_col,
            order=order,
            derivative_channel=d_col,
        ).info("Added derivative channel")
    elif win.preview_deriv_col and win.preview_deriv_col not in win.preexisting_derivs:
        win.plotter.remove_derivative_channel(win.preview_deriv_col)
    win.preview_deriv_col = ""
    win.pending_snapshot = None
    win.tab_widget.setVisible(False)
    set_toolbar_mode(win, False)


def start_split_tool(win: MainWindow) -> None:
    if win.plotter.picked_segment is None:
        warning_message("Сегмент не выбран.")
        return
    current_x = get_combobox_channel_key(win.combobox_xaxis)
    if current_x != "Time":
        win.split_prev_xaxis = current_x
        set_combobox_channel_key(win.combobox_xaxis, "Time")
        win.statusBar().showMessage(
            "Ось абсцисс переключена на Время для разделения сегмента", 4000
        )
    else:
        win.split_prev_xaxis = None
    win.plotter.splittool_start()
    win.tab_widget.setVisible(True)
    win.tab_widget.setCurrentIndex(2)
    set_toolbar_mode(win, True)


def finish_split_tool(win: MainWindow, apply: bool) -> None:
    win.treewidget_paused = True
    if apply:
        win.push_undo_snapshot()
    win.plotter.splittool_done(apply=apply)
    win.tab_widget.setVisible(False)
    set_toolbar_mode(win, False)
    prev_x = win.split_prev_xaxis
    win.split_prev_xaxis = None
    if not apply and prev_x and get_combobox_channel_key(win.combobox_xaxis) != prev_x:
        set_combobox_channel_key(win.combobox_xaxis, prev_x)
    if apply:
        win.set_dirty(True)
    win.treewidget_paused = False


_ONSET_HINTS: dict[OnsetMethod, str] = {
    OnsetMethod.SAVGOL: "Выделите передний/задний фронт пика; окно 0 = автоподбор (только для касательной).",
    OnsetMethod.LINEAR_FRONT: "Выделите прямолинейный участок фронта — прямая строится МНК без дифференцирования.",
    OnsetMethod.SEGMENTED: "Захватите участок «база + прямой фронт» — излом и ±ΔX находятся кусочно-линейной регрессией.",
}


def bind_preview_signals(win: MainWindow) -> None:
    win.spinbox_T1.valueChanged.connect(lambda _v: update_peak_preview(win))
    win.spinbox_T2.valueChanged.connect(lambda _v: update_peak_preview(win))
    win.combobox_baselinetype.currentIndexChanged.connect(
        lambda _i: update_peak_preview(win)
    )
    win.spinbox_onsettool_T1.valueChanged.connect(lambda _v: update_onset_preview(win))
    win.spinbox_onsettool_T2.valueChanged.connect(lambda _v: update_onset_preview(win))
    win.combobox_onset_method.currentIndexChanged.connect(
        lambda _i: update_onset_preview(win)
    )
    win.spinbox_onset_window.valueChanged.connect(lambda _v: update_onset_preview(win))


def update_peak_preview(win: MainWindow) -> None:
    if win.tab_widget.isHidden() or win.tab_widget.currentIndex() != 0:
        return
    curve = win.plotter.picked_curve or win.plotter.picked_segment
    if curve is None:
        return
    text = canvas_mod.render_peak_preview(
        win.plotter,
        curve,
        win.spinbox_T1.value(),
        win.spinbox_T2.value(),
        win.combobox_baselinetype.currentIndex(),
    )
    win.lbl_peak_preview.setText(text)


def update_onset_preview(win: MainWindow) -> None:
    if win.tab_widget.isHidden() or win.tab_widget.currentIndex() != 1:
        return
    peak = win.plotter.picked_peak
    if peak is None:
        return
    raw_method = win.combobox_onset_method.currentData()
    method = (
        OnsetMethod(raw_method) if isinstance(raw_method, str) else OnsetMethod.SAVGOL
    )
    win.spinbox_onset_window.setEnabled(method is OnsetMethod.SAVGOL)
    win.lbl_onset_hint.setText(_ONSET_HINTS[method])
    text = canvas_mod.render_onset_preview(
        win.plotter,
        peak,
        win.spinbox_onsettool_T1.value(),
        win.spinbox_onsettool_T2.value(),
        win.plotter.is_onset,
        method,
        int(win.spinbox_onset_window.value()),
    )
    win.lbl_onset_preview.setText(text)


def start_onset_tool(win: MainWindow, is_onset: bool = True) -> None:
    if not isinstance(win.plotter.picked_item, Peak):
        warning_message("Пик не выбран.")
        return
    if not get_combobox_channel_key(win.combobox_xaxis):
        return
    win.plotter.onsettool_start(is_onset)
    win.plotter.preview_callback = lambda: update_onset_preview(win)
    win.tab_widget.setVisible(True)
    win.tab_widget.setCurrentIndex(1)
    set_toolbar_mode(win, True)
    update_onset_preview(win)


def finish_onset_tool(win: MainWindow, apply: bool) -> None:
    win.plotter.preview_callback = None
    canvas_mod.clear_preview_artists(win.plotter)
    raw_method = win.combobox_onset_method.currentData()
    method = (
        OnsetMethod(raw_method) if isinstance(raw_method, str) else OnsetMethod.SAVGOL
    )
    win_pts = int(win.spinbox_onset_window.value())
    if apply:
        win.push_undo_snapshot()
    win.plotter.onsettool_done(apply=apply, method=method, window_pts=win_pts)
    win.tab_widget.setVisible(False)
    set_toolbar_mode(win, False)
    if apply:
        win.refresh_segments_tree()
        win.set_dirty(True)


def start_peak_tool(win: MainWindow) -> None:
    if win.plotter.picked_curve is None and win.plotter.picked_segment is None:
        warning_message("Кривая не выбрана.")
        return
    if not get_combobox_channel_key(win.combobox_xaxis):
        return
    win.plotter.peaktool_start()
    win.plotter.preview_callback = lambda: update_peak_preview(win)
    win.tab_widget.setVisible(True)
    win.tab_widget.setCurrentIndex(0)
    set_toolbar_mode(win, True)
    update_peak_preview(win)


def finish_peak_tool(win: MainWindow, apply: bool) -> None:
    win.plotter.preview_callback = None
    canvas_mod.clear_preview_artists(win.plotter)
    if apply:
        win.push_undo_snapshot()
    win.plotter.peaktool_done(apply=apply)
    win.tab_widget.setVisible(False)
    set_toolbar_mode(win, False)
    if apply:
        win.refresh_segments_tree()
        win.set_dirty(True)


def start_shift_tool(win: MainWindow) -> None:
    curve = win.plotter.picked_curve or win.plotter.picked_segment
    if not win.measurement_is_opened or curve is None:
        warning_message("Выделите кривую на графике или в списке сегментов.")
        return
    win.active_shift_curve = curve
    win.shift_backup_offset = curve.y_offset
    win.pending_snapshot = undo.capture_snapshot(win)
    win.lbl_shift_target.setText(
        f"<b>Кривая:</b> {display_channel_name(curve.channel_name)}"
    )
    win.lbl_shift_unit.setText(win.plotter.get_units(curve.channel_name))
    win.spinbox_shift_dy.blockSignals(True)
    win.spinbox_shift_dy.setValue(curve.y_offset)
    win.spinbox_shift_dy.blockSignals(False)
    win.plotter.shift_mode_curve = curve
    win.tab_widget.setVisible(True)
    win.tab_widget.setCurrentIndex(5)
    set_toolbar_mode(win, True)
    win.statusBar().showMessage(
        "Перетаскивайте кривую вверх/вниз на графике или введите ΔY", 5000
    )


def on_shift_dy_changed(win: MainWindow, offset_units: float) -> None:
    if win.active_shift_curve is None:
        return
    win.active_shift_curve.set_y_shift(offset_units)
    win.plotter.canvas.draw()


def finish_shift_tool(win: MainWindow, apply: bool) -> None:
    curve = win.active_shift_curve
    win.plotter.shift_mode_curve = None
    win.plotter.shift_drag_start_y = None
    if curve is not None:
        if not apply:
            curve.set_y_shift(win.shift_backup_offset)
        elif abs(curve.y_offset - win.shift_backup_offset) > 1e-12:
            if win.pending_snapshot is not None:
                win.undo_stack.push_before_change(win.pending_snapshot)
                win.sync_undo_actions()
            win.set_dirty(True)
    win.active_shift_curve = None
    win.pending_snapshot = None
    win.tab_widget.setVisible(False)
    set_toolbar_mode(win, False)
    win.plotter.canvas.draw()
