from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6 import QtCore, QtGui, QtWidgets

from fusion_analysis import main_window_tools as tools
from fusion_analysis.calibration_dialog import TemperatureTractDialog
from fusion_analysis.custom_widgets import (
    CurveItem,
    EditAction,
    OnsetItem,
    PeakItem,
    PropertiesAction,
    RemoveAction,
    SegmentItem,
    load_asset_icon,
    sync_segment_item_checkstate,
    update_child_items_state,
)
from fusion_analysis.measurement_data import display_channel_name
from fusion_analysis.onset_item import OnsetLine
from fusion_analysis.peak_items import MyAnn, Peak
from fusion_analysis.segment import CurveSegment
from fusion_analysis.segment_properties_window import PeakPropertiesWindow

if TYPE_CHECKING:
    from fusion_analysis.main_window import MainWindow

_SUPPORTED_DROP_EXTS = frozenset(
    {".fus", ".fusa", ".vtaz", ".tda", ".fus-mdt", ".fus-fmdt"}
)


def setup_context_menu(win: MainWindow) -> None:
    """Создаёт контекстное меню дерева и полотна графика и связывает сигналы."""
    win.cm = QtWidgets.QMenu(win)
    win.cm_name = QtGui.QAction()
    win.cm_name.setEnabled(False)
    win.cm.addAction(win.cm_name)
    win.cm_edit = EditAction(win)
    win.cm_edit.signal_edit_requested.connect(win._on_edit_requested)  # noqa: SLF001
    win.cm.addAction(win.cm_edit)
    win.cm_remove = RemoveAction(win)
    win.cm_remove.signal_about_to_remove.connect(win.push_undo_snapshot)
    win.cm_remove.signal_removed.connect(win.on_object_removed)
    win.cm.addAction(win.cm_remove)
    win.cm_prop = PropertiesAction(win)
    win.cm_prop.signal_about_to_apply.connect(win.push_undo_snapshot)
    win.cm_prop.signal_prop_applied.connect(win.on_properties_applied)
    win.cm_prop.signal_peak_props_requested.connect(win.open_peak_inspector)
    win.cm.addAction(win.cm_prop)


def bind_tool_buttons(win: MainWindow) -> None:
    """Подключает сигналы кнопок тулбара и инлайн-панелей инструментов анализа."""
    win.btn_peaktool.clicked.connect(win.on_click_peaktool_start)
    win.buttonbox_peak.accepted.connect(lambda: win.on_click_peaktool_done(apply=True))
    win.buttonbox_peak.rejected.connect(lambda: win.on_click_peaktool_done(apply=False))
    win.btn_onsettool.clicked.connect(lambda: win.on_click_onsettool_start())
    win.btn_endtool.clicked.connect(
        lambda: win.on_click_onsettool_start(is_onset=False)
    )
    win.buttonbox_onset.accepted.connect(
        lambda: win.on_click_onsettool_done(apply=True)
    )
    win.buttonbox_onset.rejected.connect(
        lambda: win.on_click_onsettool_done(apply=False)
    )
    win.btn_split.clicked.connect(win.on_click_splittool_start)
    win.buttonbox_split.accepted.connect(
        lambda: win.on_click_splittool_done(apply=True)
    )
    win.buttonbox_split.rejected.connect(
        lambda: win.on_click_splittool_done(apply=False)
    )
    win.btn_smoothtool.clicked.connect(win.on_click_smoothtool_start)
    win.spinbox_smooth_win.valueChanged.connect(
        lambda val: tools.on_smooth_win_changed(win, val)
    )
    win.btn_smooth_reset.clicked.connect(lambda: win.spinbox_smooth_win.setValue(0))
    win.buttonbox_smooth.accepted.connect(
        lambda: win.on_click_smoothtool_done(apply=True)
    )
    win.buttonbox_smooth.rejected.connect(
        lambda: win.on_click_smoothtool_done(apply=False)
    )
    win.btn_shiftsegment.clicked.connect(win.on_click_shifttool_start)
    win.spinbox_shift_dy.valueChanged.connect(
        lambda val: tools.on_shift_dy_changed(win, val)
    )
    win.btn_shift_reset.clicked.connect(lambda: win.spinbox_shift_dy.setValue(0.0))
    win.buttonbox_shift.accepted.connect(
        lambda: win.on_click_shifttool_done(apply=True)
    )
    win.buttonbox_shift.rejected.connect(
        lambda: win.on_click_shifttool_done(apply=False)
    )
    win.btn_derivtool.clicked.connect(win.on_click_derivtool_start)
    win.combobox_derivative_order.currentIndexChanged.connect(
        lambda _idx: tools.on_deriv_order_preview_changed(win)
    )
    win.buttonbox_deriv.accepted.connect(
        lambda: win.on_click_derivtool_done(apply=True)
    )
    win.buttonbox_deriv.rejected.connect(
        lambda: win.on_click_derivtool_done(apply=False)
    )


def open_tract_dialog(win: MainWindow) -> None:
    if win.tract_summary is None:
        return
    if win.tract_dialog is None:
        win.tract_dialog = TemperatureTractDialog(win.tract_summary, parent=win)
    else:
        win.tract_dialog.set_summary(win.tract_summary)
    win.tract_dialog.show()
    win.tract_dialog.raise_()
    win.tract_dialog.activateWindow()


def open_peak_inspector(win: MainWindow, peak: Peak) -> None:
    if win.peak_inspector is None:
        win.peak_inspector = PeakPropertiesWindow(peak, parent=win)
        win.peak_inspector.before_peak_change.connect(win.push_undo_snapshot)
        win.peak_inspector.peak_changed.connect(win.on_properties_applied)
    else:
        win.peak_inspector.set_peak(peak)
    win.peak_inspector.show()
    win.peak_inspector.raise_()
    win.peak_inspector.activateWindow()


def on_treewidget_selection_changed(win: MainWindow) -> None:
    if win.plotter is None or win.treewidget_paused:
        return
    selected = win.treewidget_segments.selectedItems()
    if not selected:
        win.plotter.clear_selection()
        return
    first_item, *_ = selected
    if first_item.checkState(0) == QtCore.Qt.CheckState.Unchecked:
        win.plotter.clear_selection()
        return
    if isinstance(first_item, (CurveItem, SegmentItem)):
        win.plotter.select_curve_directly(first_item.artist)
        win.on_pick_segment(True)
        win.on_pick_peak(False)
    elif isinstance(first_item, PeakItem):
        win.plotter.select_peak_directly(first_item.artist)
        win.on_pick_segment(False)
        win.on_pick_peak(True)
    else:
        win.plotter.clear_selection()
    win.plotter.canvas.draw()


def on_treewidget_changed(
    win: MainWindow, item: QtWidgets.QTreeWidgetItem, _col: int = 0
) -> None:
    if win.measurement_is_opened and not win.treewidget_paused:
        win.treewidget_paused = True
        state = item.checkState(0) == QtCore.Qt.CheckState.Checked
        if isinstance(item, SegmentItem):
            item.artist.set_visible_all(state)
            update_child_items_state(item)
        elif isinstance(item, CurveItem):
            item.artist.set_visible(state)
            update_child_items_state(item)
            parent_seg = item.parent()
            if isinstance(parent_seg, SegmentItem):
                sync_segment_item_checkstate(parent_seg)
            win.plotter.sync_aux_axes_visibility()
        elif isinstance(item, (PeakItem, OnsetItem)):
            item.artist.set_visible(state)
        win.plotter.sync_aux_axes_visibility()
        win.plotter.autoscale(redraw=False)
        win.treewidget_paused = False
        win.set_dirty(True)
        win.plotter.canvas.draw()


def cm_popup(win: MainWindow, tpl: tuple[Any, QtCore.QPoint]) -> None:
    obj, pos = tpl
    match obj:
        case CurveSegment():
            ch_disp = display_channel_name(obj.channel_name)
            name = f"Кривая {ch_disp} (Сегмент {obj.parent_segment.index})"
            win.cm_edit.setVisible(False)
            win.cm_remove.setVisible(bool(obj.is_derivative))
        case Peak():
            name = f"Пик {obj.area}"
            win.cm_edit.setVisible(True)
            win.cm_remove.setVisible(True)
        case OnsetLine():
            t_val = obj.info.get(obj.temp_axis)
            t_u = obj.units.get(obj.temp_axis, "")
            name = f"{obj.t}: {t_val:.2f} {t_u}".strip() if t_val is not None else obj.t
            win.cm_edit.setVisible(True)
            win.cm_remove.setVisible(True)
        case _:
            return
    win.cm_name.setText(name)
    win.cm_edit.obj = obj
    win.cm_remove.obj = obj
    win.cm_prop.obj = obj
    win.cm.popup(pos)


def refresh_theme_icons(win: MainWindow) -> None:
    for btn, icon_name in (
        (win.btn_shiftsegment, "shift.svg"),
        (win.btn_split, "split.svg"),
        (win.btn_peaktool, "peak.svg"),
        (win.btn_onsettool, "onset.svg"),
        (win.btn_endtool, "end.svg"),
        (win.btn_smoothtool, "smooth.svg"),
        (win.btn_derivtool, "derivative.svg"),
    ):
        btn.setIcon(load_asset_icon(icon_name))
    win.mode_tabs.setTabIcon(0, load_asset_icon("peak.svg"))
    it = QtWidgets.QTreeWidgetItemIterator(win.treewidget_segments)
    while it.value() is not None:
        node = it.value()
        if isinstance(node, (SegmentItem, CurveItem, PeakItem, OnsetItem)):
            node.refresh_icon()
        it += 1


def on_pick(
    win: MainWindow, item: CurveSegment | Peak | OnsetLine | MyAnn | None
) -> None:
    match item:
        case CurveSegment():
            win.on_pick_segment(True)
            win.on_pick_peak(False)
            win.treewidget_handler.select_curve_item(item)
        case Peak() | OnsetLine():
            win.on_pick_segment(False)
            win.on_pick_peak(isinstance(item, Peak))
            win.treewidget_handler.select_artist_item(item)
            if (
                isinstance(item, Peak)
                and win.peak_inspector is not None
                and win.peak_inspector.isVisible()
            ):
                win.peak_inspector.set_peak(item)
        case None:
            win.on_pick_segment(False)
            win.on_pick_peak(False)
            win.treewidget_segments.blockSignals(True)
            win.treewidget_segments.clearSelection()
            win.treewidget_segments.blockSignals(False)


def open_tree_context_menu(win: MainWindow, pos: QtCore.QPoint) -> None:
    item = win.treewidget_segments.itemAt(pos)
    if isinstance(item, (CurveItem, PeakItem, OnsetItem)):
        cm_popup(
            win, (item.artist, win.treewidget_segments.viewport().mapToGlobal(pos))
        )


def accepts_drop_event(event: QtGui.QDragEnterEvent) -> bool:
    return event.mimeData().hasUrls() and any(
        Path(u.toLocalFile()).suffix.lower() in _SUPPORTED_DROP_EXTS
        for u in event.mimeData().urls()
    )


def first_dropped_supported_path(event: QtGui.QDropEvent) -> Path | None:
    for url in event.mimeData().urls():
        candidate = Path(url.toLocalFile())
        if candidate.suffix.lower() in _SUPPORTED_DROP_EXTS and candidate.is_file():
            return candidate
    return None
