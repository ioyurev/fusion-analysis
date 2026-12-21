from __future__ import annotations

from typing import TYPE_CHECKING

from loguru import logger as log
from PySide6 import QtWidgets

from fusion_analysis.custom_widgets import layoutSetEnabled
from fusion_analysis.helpers import warning_message
from fusion_analysis.segment import CurveSegment, OnsetLine, Peak

if TYPE_CHECKING:
    from fusion_analysis.main_window import MainWindow


def sync_toolbar_enabled(win: MainWindow) -> None:
    has_curve = win.measurement_is_opened and (
        win.plotter.picked_curve is not None or win.plotter.picked_segment is not None
    )
    has_peak = win.measurement_is_opened and isinstance(win.plotter.picked_item, Peak)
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
        item.remove(redraw=True)
        win.on_object_removed()


def start_smooth_tool(win: MainWindow) -> None:
    curve = win.plotter.picked_curve or win.plotter.picked_segment
    if not win.measurement_is_opened or curve is None:
        warning_message("Выделите кривую на графике или в списке сегментов.")
        return
    win.active_smooth_ch = curve.channel_name
    win.lbl_smooth_target.setText(f"<b>Кривая:</b> {win.active_smooth_ch}")
    win.smooth_backup = dict(win.measurement_data.smoothing_windows)
    init_win = int(win.measurement_data.smoothing_windows.get(win.active_smooth_ch, 1))
    win.spinbox_smooth_win.blockSignals(True)
    win.spinbox_smooth_win.setValue(max(1, init_win))
    win.spinbox_smooth_win.blockSignals(False)
    win.plotter.show_smoothing_ghost(win.active_smooth_ch)
    win.tab_widget.setVisible(True)
    win.tab_widget.setCurrentIndex(3)
    set_toolbar_mode(win, True)


def on_smooth_win_changed(win: MainWindow, win_val: int) -> None:
    if not win.measurement_is_opened or not win.active_smooth_ch:
        return
    ch = win.active_smooth_ch
    win.measurement_data.apply_channel_smoothing(ch, int(win_val))
    win.plotter.apply_live_smoothing(ch, int(win_val))


def finish_smooth_tool(win: MainWindow, apply: bool) -> None:
    if not apply and win.active_smooth_ch:
        ch = win.active_smooth_ch
        prev_w = int(win.smooth_backup.get(ch, 1))
        win.measurement_data.apply_channel_smoothing(ch, prev_w)
        win.plotter.apply_live_smoothing(ch, prev_w)
    elif apply:
        win.sync_smoothed_to_record()
        win.set_dirty(True)
        log.bind(
            channel=win.active_smooth_ch,
            window=int(win.spinbox_smooth_win.value()),
            smoothing_windows=dict(win.measurement_data.smoothing_windows),
        ).info("Applied channel smoothing")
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
    win.preexisting_derivs = (
        set(win.plotter.segments_dta[0].curves.keys())  # noqa: MI001
        if win.plotter.segments_dta
        else set()
    )
    win.preview_deriv_col = ""
    win.lbl_deriv_target.setText(f"<b>Исходная кривая:</b> {win.active_deriv_ch}")
    win.tab_widget.setVisible(True)
    win.tab_widget.setCurrentIndex(4)
    set_toolbar_mode(win, True)
    update_deriv_preview(win)


def finish_deriv_tool(win: MainWindow, apply: bool) -> None:
    if apply and win.active_deriv_ch:
        x_col = win.combobox_xaxis.currentText() or "Time"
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
    win.tab_widget.setVisible(False)
    set_toolbar_mode(win, False)


def start_split_tool(win: MainWindow) -> None:
    if win.plotter.picked_segment is None:
        warning_message("Сегмент не выбран.")
        return
    current_x = win.combobox_xaxis.currentText()
    if current_x != "Time":
        win.split_prev_xaxis = current_x
        win.combobox_xaxis.setCurrentText("Time")
        win.statusBar().showMessage(
            "Ось абсцисс переключена на Time для разделения сегмента", 4000
        )
    else:
        win.split_prev_xaxis = None
    win.plotter.splittool_start()
    win.tab_widget.setVisible(True)
    win.tab_widget.setCurrentIndex(2)
    set_toolbar_mode(win, True)


def finish_split_tool(win: MainWindow, apply: bool) -> None:
    win.treewidget_paused = True
    win.plotter.splittool_done(apply=apply)
    win.tab_widget.setVisible(False)
    set_toolbar_mode(win, False)
    prev_x = win.split_prev_xaxis
    win.split_prev_xaxis = None
    if not apply and prev_x and win.combobox_xaxis.currentText() != prev_x:
        win.combobox_xaxis.setCurrentText(prev_x)
    if apply:
        win.set_dirty(True)
    win.treewidget_paused = False


def start_onset_tool(win: MainWindow, is_onset: bool = True) -> None:
    if not isinstance(win.plotter.picked_item, Peak):
        warning_message("Пик не выбран.")
        return
    if not win.combobox_xaxis.currentText():
        return
    win.plotter.onsettool_start(is_onset)
    win.tab_widget.setVisible(True)
    win.tab_widget.setCurrentIndex(1)
    set_toolbar_mode(win, True)


def finish_onset_tool(win: MainWindow, apply: bool) -> None:
    win.plotter.onsettool_done(apply=apply)
    win.tab_widget.setVisible(False)
    set_toolbar_mode(win, False)
    if apply:
        win.refresh_segments_tree()
        win.set_dirty(True)


def start_peak_tool(win: MainWindow) -> None:
    if win.plotter.picked_curve is None and win.plotter.picked_segment is None:
        warning_message("Кривая не выбрана.")
        return
    if not win.combobox_xaxis.currentText():
        return
    win.plotter.peaktool_start()
    win.tab_widget.setVisible(True)
    win.tab_widget.setCurrentIndex(0)
    set_toolbar_mode(win, True)


def finish_peak_tool(win: MainWindow, apply: bool) -> None:
    win.plotter.peaktool_done(apply=apply)
    win.tab_widget.setVisible(False)
    set_toolbar_mode(win, False)
    if apply:
        win.refresh_segments_tree()
        win.set_dirty(True)
