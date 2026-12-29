from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from fusion_common import (
    ANALYSIS_ICON_BG,
    resolve_ui_icon,
    show_fusion_about,
)
from loguru import logger as log
from PySide6 import QtCore, QtGui, QtWidgets

from fusion_analysis import main_window_tools as tools
from fusion_analysis import peak_onset_tools, tree_actions, undo
from fusion_analysis import session_controller as sessions
from fusion_analysis.config import (
    DEFAULT_CONFIG_PATH,
    AnalysisConfig,
    get_last_dir,
    read_config,
    set_last_dir,
    write_config,
)
from fusion_analysis.custom_widgets import (
    EditAction,
    PropertiesAction,
    RemoveAction,
    SegmentItem,
    TreeWidgetHandler,
    load_asset_icon,
)
from fusion_analysis.importers import ImportSource
from fusion_analysis.main_window_ui import MainWindowUi
from fusion_analysis.onset_item import OnsetLine
from fusion_analysis.peak_items import MyAnn, Peak
from fusion_analysis.plot_canvas import PlotterControls, get_combobox_channel_key
from fusion_analysis.plotter import Plotter
from fusion_analysis.summary_table_dialog import SummaryTableDialog
from fusion_analysis.version import VERSION
from fusion_analysis.video_overlay.tab import VideoOverlayTab

if TYPE_CHECKING:
    from fusion_analysis.calibration_dialog import TemperatureTractDialog
    from fusion_analysis.calibration_info import TemperatureTractSummary
    from fusion_analysis.measurement_data import MeasurementData
    from fusion_analysis.segment import CurveSegment, SegmentDTA
    from fusion_analysis.segment_properties_window import PeakPropertiesWindow


class MainWindow(MainWindowUi):
    measurement_data: MeasurementData
    plotter: Plotter
    video_overlay_tab: VideoOverlayTab
    cm: QtWidgets.QMenu
    cm_name: QtGui.QAction
    cm_edit: EditAction
    cm_remove: RemoveAction
    cm_prop: PropertiesAction

    def __init__(self, scale: float) -> None:
        self.list_segments: list[SegmentItem] = []
        super().__init__()
        self.build_ui()

        self.config: AnalysisConfig = read_config()
        log.bind(
            version=VERSION,
            scale=scale,
            config_path=str(DEFAULT_CONFIG_PATH),
            **self.config.model_dump(mode="json"),
        ).info("Fusion Analysis MainWindow initialized")
        controls = PlotterControls(
            spinbox_t=self.spinbox_t,
            spinbox_T1=self.spinbox_T1,
            spinbox_T2=self.spinbox_T2,
            spinbox_onsettool_T1=self.spinbox_onsettool_T1,
            spinbox_onsettool_T2=self.spinbox_onsettool_T2,
            combobox_xaxis=self.combobox_xaxis,
            combobox_baselinetype=self.combobox_baselinetype,
        )
        self.plotter = Plotter(self, scale=scale, controls=controls)
        self.plotter.config = self.config.Plotter
        self.showMaximized()
        self.plotter.signal_pick.connect(self.on_pick)
        self.plotter.signal_cm.connect(self.cm_popup)
        self.plotter.signal_split.connect(self.on_split_done)
        self.plotter.last_png_dir = get_last_dir(self.config, "export_png")
        self.plotter.signal_shift_changed.connect(self._on_plot_shift_changed)
        self.plotter.signal_png_exported.connect(self._on_png_exported)
        self.peak_inspector: PeakPropertiesWindow | None = None
        self.tract_dialog: TemperatureTractDialog | None = None
        self.tract_summary: TemperatureTractSummary | None = None

        self.plotLayout.addWidget(self.plotter.canvas)
        self.plotLayout.addWidget(self.plotter.toolbar)

        self.action_about.triggered.connect(
            lambda: show_fusion_about(
                app_title="Fusion Analysis",
                version_str=VERSION,
                description=(
                    "Программа для обработки, анализа пиков и видео-синхронизации "
                    "данных термического анализа (ВТА, ДТА, ДСК, ТГА)."
                ),
                repo_slug="fusion-analysis",
                icon_bg_color=ANALYSIS_ICON_BG,
                zenodo_doi="10.5281/zenodo.24275025",
                parent=self,
            )
        )
        self.action_config.triggered.connect(self.on_click_config)
        self.action_open.triggered.connect(
            lambda: self.on_click_open(source=ImportSource.FUSION)
        )
        st = QtWidgets.QStyle.StandardPixmap
        ti = QtGui.QIcon.ThemeIcon
        self.action_save = QtGui.QAction(
            resolve_ui_icon(ti.DocumentSave, st.SP_DialogSaveButton),
            "Сохранить анализ (.fusa)",
            self,
        )
        self.action_save.setShortcut(QtGui.QKeySequence.StandardKey.Save)
        self.action_save.setEnabled(False)
        self.action_save.triggered.connect(
            lambda: self.on_click_save_analysis(save_as=False)
        )
        self.menu_file.insertAction(self.action_close, self.action_save)

        self.action_save_analysis = QtGui.QAction(
            resolve_ui_icon(ti.DocumentSaveAs, st.SP_DialogSaveButton),
            "Сохранить анализ как (.fusa)...",
            self,
        )
        self.action_save_analysis.setShortcut(QtGui.QKeySequence("Ctrl+Shift+S"))
        self.action_save_analysis.setEnabled(False)
        self.action_save_analysis.triggered.connect(
            lambda: self.on_click_save_analysis(save_as=True)
        )
        self.menu_file.insertAction(self.action_close, self.action_save_analysis)

        self.action_netzsch.triggered.connect(
            lambda: self.on_click_open(source=ImportSource.NETZSCH)
        )
        self.action_setaram.triggered.connect(
            lambda: self.on_click_open(source=ImportSource.SETARAM)
        )
        self.action_max6675.triggered.connect(
            lambda: self.on_click_open(source=ImportSource.MAX6675)
        )
        self.action_summary_table = QtGui.QAction(
            resolve_ui_icon(ti.DocumentProperties, st.SP_FileDialogListView),
            "Сводная таблица пиков и переходов",
            self,
        )
        self.action_summary_table.setEnabled(False)
        self.action_summary_table.triggered.connect(self._open_summary_table)
        self.menu_tools.addAction(self.action_summary_table)
        self.action_close.triggered.connect(self.on_click_close)
        self.action_undo.triggered.connect(self.on_click_undo)
        self.action_redo.triggered.connect(self.on_click_redo)

        tree_actions.setup_context_menu(self)

        self.smooth_backup: dict[str, int] = {}
        self.active_smooth_ch: str = ""
        self.active_shift_curve: CurveSegment | None = None
        self.shift_backup_offset: float = 0.0
        self.editing_peak: Peak | None = None
        self.editing_onset: OnsetLine | None = None
        self.active_deriv_ch: str = ""
        self.preview_deriv_col: str = ""
        self.preexisting_derivs: set[str] = set()
        tree_actions.bind_tool_buttons(self)

        self.checkbox_exo_up = QtWidgets.QCheckBox("Экзоэффект вверх (exo↑)", self)
        self.checkbox_exo_up.setChecked(True)
        self.checkbox_exo_up.setEnabled(False)
        self.checkbox_exo_up.toggled.connect(self._on_exo_direction_toggled)
        self.leftpanel.addWidget(self.checkbox_exo_up, 3, 0, 1, 2)

        self.lbl_passport = QtWidgets.QLabel("Паспорт: файл не открыт")
        self.lbl_passport.setWordWrap(True)
        self.lbl_passport.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        self.lbl_passport.setContentsMargins(6, 4, 6, 4)
        self.leftpanel.addWidget(self.lbl_passport, 4, 0, 1, 2)
        self.btn_tract_details = QtWidgets.QPushButton("Термопара и калибровка")
        self.btn_tract_details.setEnabled(False)
        self.btn_tract_details.clicked.connect(self.open_tract_dialog)
        self.leftpanel.addWidget(self.btn_tract_details, 5, 0, 1, 2)

        self.checkbox_grid.stateChanged.connect(self.on_checkbox_grid_changed)
        self.combobox_xaxis.currentIndexChanged.connect(self.on_combobox_changed)

        tab_bar = self.tab_widget.tabBar()
        if tab_bar is not None:
            tab_bar.setVisible(False)
        self.tab_widget.setVisible(False)

        analysis_page = self.takeCentralWidget()
        if analysis_page is None:
            raise RuntimeError("Central widget is missing")
        self.mode_tabs = QtWidgets.QTabWidget(self)
        self.video_overlay_tab = VideoOverlayTab(parent=self)
        self.mode_tabs.addTab(
            analysis_page, load_asset_icon("peak.svg"), "Анализ кривых"
        )
        QtGui.QGuiApplication.styleHints().colorSchemeChanged.connect(
            self._refresh_theme_icons
        )
        self.mode_tabs.addTab(
            self.video_overlay_tab,
            resolve_ui_icon(
                QtGui.QIcon.ThemeIcon.CameraVideo,
                QtWidgets.QStyle.StandardPixmap.SP_MediaPlay,
            ),
            "Видео-оверлей ВТА",
        )
        self.setCentralWidget(self.mode_tabs)

        self.treewidget_handler = TreeWidgetHandler(
            self.treewidget_segments, self.plotter
        )
        self.treewidget_paused = False
        self.treewidget_segments.itemChanged.connect(self.on_treewidget_changed)
        self.treewidget_segments.itemSelectionChanged.connect(
            self.on_treewidget_selection_changed
        )
        self.treewidget_segments.customContextMenuRequested.connect(
            self._on_tree_context_menu
        )
        self.empty_state.open_requested.connect(
            lambda: self.on_click_open(source=ImportSource.FUSION)
        )
        self.empty_state.import_netzsch_requested.connect(
            lambda: self.on_click_open(source=ImportSource.NETZSCH)
        )
        self.empty_state.import_setaram_requested.connect(
            lambda: self.on_click_open(source=ImportSource.SETARAM)
        )
        self.empty_state.recent_selected.connect(self._open_recent_path)
        self.empty_state.set_recent_files(self.config.recent_files)
        self.setAcceptDrops(True)

        self.measurement_is_opened = False
        self.comboboxes_is_set = False
        self.dirty = False
        self.current_fusa_path: Path | None = None
        self.base_window_title = "Fusion Analysis"
        self.split_prev_xaxis: str | None = None
        self.undo_stack = undo.AnalysisUndoStack()
        self.pending_snapshot: undo.AnalysisSnapshot | None = None

        peak_onset_tools.bind_preview_signals(self)
        self._sc_escape = QtGui.QShortcut(QtGui.QKeySequence("Escape"), self)
        self._sc_escape.activated.connect(lambda: tools.cancel_active_tool(self))
        self._sc_delete = QtGui.QShortcut(QtGui.QKeySequence("Delete"), self)
        self._sc_delete.activated.connect(lambda: tools.delete_selected_item(self))

    def update_window_title(self) -> None:
        self.setWindowTitle(f"{self.base_window_title}{' *' if self.dirty else ''}")

    def set_dirty(self, dirty: bool) -> None:
        self.dirty = bool(dirty)
        self.update_window_title()
        self.action_save.setEnabled(self.measurement_is_opened)

    def sync_toolbar_enabled(self) -> None:
        tools.sync_toolbar_enabled(self)

    def open_tract_dialog(self) -> None:
        tree_actions.open_tract_dialog(self)

    def open_peak_inspector(self, peak: Peak) -> None:
        tree_actions.open_peak_inspector(self, peak)

    def _on_png_exported(self, path_str: str) -> None:
        set_last_dir(self.config, "export_png", Path(path_str))
        write_config(self.config)
        self.plotter.last_png_dir = get_last_dir(self.config, "export_png")

    def _on_edit_requested(self, obj: object) -> None:
        if not self.measurement_is_opened or not self.tab_widget.isHidden():
            return
        if isinstance(obj, Peak):
            peak_onset_tools.start_edit_peak_tool(self, obj)
        elif isinstance(obj, OnsetLine):
            peak_onset_tools.start_edit_onset_tool(self, obj)

    def on_object_removed(self) -> None:
        if self.peak_inspector is not None:
            self.peak_inspector.close()
        self.refresh_segments_tree()
        self.set_dirty(True)

    def on_properties_applied(self) -> None:
        self.plotter.canvas.draw()
        self.set_dirty(True)

    def refresh_segments_tree(self) -> None:
        self.treewidget_paused = True
        self.treewidget_handler.on_split()
        self.treewidget_paused = False

    def sync_smoothed_to_record(self) -> None:
        self.measurement_data.sync_smoothed_to_record()
        if self.measurement_data.record is not None:
            self.video_overlay_tab.set_loaded_record(self.measurement_data.record)

    def on_click_smoothtool_start(self) -> None:
        tools.start_smooth_tool(self)

    def on_click_smoothtool_done(self, apply: bool) -> None:
        tools.finish_smooth_tool(self, apply=apply)

    def on_click_derivtool_start(self) -> None:
        tools.start_deriv_tool(self)

    def on_click_derivtool_done(self, apply: bool) -> None:
        tools.finish_deriv_tool(self, apply=apply)

    def on_click_splittool_start(self) -> None:
        tools.start_split_tool(self)

    def on_click_splittool_done(self, apply: bool) -> None:
        tools.finish_split_tool(self, apply=apply)

    def on_click_onsettool_start(self, is_onset: bool = True) -> None:
        peak_onset_tools.start_onset_tool(self, is_onset=is_onset)

    def on_click_onsettool_done(self, apply: bool) -> None:
        peak_onset_tools.finish_onset_tool(self, apply=apply)

    def on_click_peaktool_start(self) -> None:
        peak_onset_tools.start_peak_tool(self)

    def on_click_peaktool_done(self, apply: bool) -> None:
        peak_onset_tools.finish_peak_tool(self, apply=apply)

    def on_click_shifttool_start(self) -> None:
        tools.start_shift_tool(self)

    def on_click_shifttool_done(self, apply: bool) -> None:
        tools.finish_shift_tool(self, apply=apply)

    def _on_plot_shift_changed(self, offset_units: float) -> None:
        self.spinbox_shift_dy.blockSignals(True)
        self.spinbox_shift_dy.setValue(offset_units)
        self.spinbox_shift_dy.blockSignals(False)

    def push_undo_snapshot(self) -> None:
        if self.measurement_is_opened:
            self.undo_stack.push_before_change(undo.capture_snapshot(self))
            self.sync_undo_actions()

    def sync_undo_actions(self) -> None:
        self.action_undo.setEnabled(self.undo_stack.can_undo)
        self.action_redo.setEnabled(self.undo_stack.can_redo)

    def on_click_undo(self) -> None:
        if not self.measurement_is_opened or self.tab_widget.isVisible():
            return
        snap = self.undo_stack.undo(undo.capture_snapshot(self))
        if snap is not None:
            undo.apply_snapshot(self, snap)
            self.sync_undo_actions()

    def on_click_redo(self) -> None:
        if not self.measurement_is_opened or self.tab_widget.isVisible():
            return
        snap = self.undo_stack.redo(undo.capture_snapshot(self))
        if snap is not None:
            undo.apply_snapshot(self, snap)
            self.sync_undo_actions()

    def on_click_save_analysis(self, *, save_as: bool = False) -> None:
        sessions.save_analysis(self, save_as=save_as)

    def on_click_config(self) -> None:
        sessions.open_config_dialog(self)

    def on_click_close(self) -> None:
        if not sessions.confirm_save_if_dirty(self, "закрыть файл"):
            return
        sessions.close_measurement_internal(self)

    def on_click_open(self, source: ImportSource = ImportSource.FUSION) -> None:
        sessions.open_measurement(self, source=source)

    def init_measurement(self) -> None:
        sessions.init_measurement(self)

    def _open_summary_table(self) -> None:
        if self.measurement_is_opened:
            SummaryTableDialog(self.plotter.segments_dta, parent=self).exec()

    def _on_exo_direction_toggled(self, checked: bool) -> None:
        if not self.measurement_is_opened:
            return
        self.measurement_data.exo = 1 if checked else 0
        self.plotter.measurement_exo = self.measurement_data.exo
        self.plotter.set_exo()
        self.plotter.canvas.draw()

    def on_checkbox_grid_changed(self, state: int) -> None:
        self.plotter.gridSetVisible(state == 2)

    def on_combobox_changed(self, _index: int) -> None:
        if self.comboboxes_is_set:
            self.update_selector_labels(get_combobox_channel_key(self.combobox_xaxis))
            self.plotter.updateAxes()

    def on_treewidget_selection_changed(self) -> None:
        tree_actions.on_treewidget_selection_changed(self)

    def on_treewidget_changed(
        self, item: QtWidgets.QTreeWidgetItem, _col: int = 0
    ) -> None:
        tree_actions.on_treewidget_changed(self, item, _col)

    def cm_popup(self, tpl: tuple[Any, QtCore.QPoint]) -> None:
        tree_actions.cm_popup(self, tpl)

    def _refresh_theme_icons(
        self, _scheme: QtCore.Qt.ColorScheme | None = None
    ) -> None:
        tree_actions.refresh_theme_icons(self)

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if not sessions.confirm_save_if_dirty(self, "закрыть программу"):
            event.ignore()
            return
        if self.video_overlay_tab is not None:
            self.video_overlay_tab.shutdown()
        super().closeEvent(event)

    def on_pick_segment(self, state: bool) -> None:
        self.btn_peaktool.setEnabled(state)
        self.btn_shiftsegment.setEnabled(state)
        self.btn_split.setEnabled(state)
        self.btn_smoothtool.setEnabled(state)
        self.btn_derivtool.setEnabled(state)

    def on_pick_peak(self, state: bool) -> None:
        self.btn_onsettool.setEnabled(state)
        self.btn_endtool.setEnabled(state)

    def on_pick(self, item: CurveSegment | Peak | OnsetLine | MyAnn | None) -> None:
        tree_actions.on_pick(self, item)

    def _open_recent_path(self, raw_path: str) -> None:
        if sessions.confirm_save_if_dirty(self, "открыть другой файл"):
            sessions.open_measurement_path(
                self, Path(raw_path), source=ImportSource.FUSION
            )

    def _on_tree_context_menu(self, pos: QtCore.QPoint) -> None:
        tree_actions.open_tree_context_menu(self, pos)

    def dragEnterEvent(self, event: QtGui.QDragEnterEvent) -> None:
        if tree_actions.accepts_drop_event(event):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event: QtGui.QDropEvent) -> None:
        candidate = tree_actions.first_dropped_supported_path(event)
        if candidate is not None:
            self._open_recent_path(str(candidate))
            event.acceptProposedAction()
            return
        super().dropEvent(event)

    def on_split_done(self, _tpl: tuple[SegmentDTA, SegmentDTA, int]) -> None:
        self.treewidget_handler.on_split()
