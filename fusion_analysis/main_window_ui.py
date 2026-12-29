from __future__ import annotations

from fusion_common import (
    ANALYSIS_ICON_BG,
    resolve_ui_icon,
    show_fusion_docs,
    show_fusion_license,
    show_fusion_logs,
)
from PySide6 import QtCore, QtGui, QtWidgets

from fusion_analysis.config import APPDATA_PATH
from fusion_analysis.custom_widgets import MySpinBox, load_asset_icon
from fusion_analysis.empty_state import EmptyStateWidget
from fusion_analysis.helpers import configure_dialog_buttons
from fusion_analysis.onset_math import ONSET_METHOD_LABELS


class MainWindowUi(QtWidgets.QMainWindow):
    """Базовый каркас виджетов, меню и инлайн-панелей главного окна."""

    def build_ui(self) -> None:
        self.setWindowTitle("Fusion Analysis")
        self.resize(1024, 768)
        central = QtWidgets.QWidget(self)
        self.setCentralWidget(central)
        root_layout = QtWidgets.QHBoxLayout(central)
        root_layout.setContentsMargins(6, 6, 6, 6)
        self.main_splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        root_layout.addWidget(self.main_splitter)

        left_container = QtWidgets.QWidget()
        left_container.setMinimumWidth(220)
        self.leftpanel = QtWidgets.QGridLayout(left_container)
        self.leftpanel.setContentsMargins(0, 0, 4, 0)
        self.leftpanel.addWidget(
            QtWidgets.QLabel("<b>Настройки отображения графика</b>"), 0, 0, 1, 2
        )
        self.leftpanel.addWidget(QtWidgets.QLabel("Ось абсцисс (X):"), 1, 0)
        self.combobox_xaxis = QtWidgets.QComboBox()
        self.combobox_xaxis.setEnabled(False)
        self.leftpanel.addWidget(self.combobox_xaxis, 1, 1)

        self.checkbox_grid = QtWidgets.QCheckBox("Включить сетку")
        self.checkbox_grid.setEnabled(False)
        self.leftpanel.addWidget(self.checkbox_grid, 2, 0, 1, 2)

        self.leftpanel.addWidget(
            QtWidgets.QLabel("<b>Список сегментов</b>"), 10, 0, 1, 2
        )
        self.treewidget_segments = QtWidgets.QTreeWidget()
        self.treewidget_segments.setHeaderHidden(True)
        self.treewidget_segments.setContextMenuPolicy(
            QtCore.Qt.ContextMenuPolicy.CustomContextMenu
        )
        self.leftpanel.addWidget(self.treewidget_segments, 11, 0, 1, 2)
        self.main_splitter.addWidget(left_container)

        right_container = QtWidgets.QWidget()
        self.rightpanel = QtWidgets.QGridLayout(right_container)
        self.rightpanel.setContentsMargins(4, 0, 0, 0)
        self.toolbar = QtWidgets.QHBoxLayout()
        self.btn_shiftsegment = QtWidgets.QPushButton(
            load_asset_icon("shift.svg"), "Сдвиг"
        )
        self.btn_shiftsegment.setToolTip("Перемещение сегмента по оси Y")
        self.btn_split = QtWidgets.QPushButton(
            load_asset_icon("split.svg"), "Разделить"
        )
        self.btn_split.setToolTip("Разделить сегмент на два")
        self.btn_peaktool = QtWidgets.QPushButton(load_asset_icon("peak.svg"), "Пик")
        self.btn_peaktool.setToolTip("Выделение пика")
        self.btn_onsettool = QtWidgets.QPushButton(
            load_asset_icon("onset.svg"), "Начало"
        )
        self.btn_onsettool.setToolTip("Найти начало пика")
        self.btn_endtool = QtWidgets.QPushButton(load_asset_icon("end.svg"), "Конец")
        self.btn_endtool.setToolTip("Найти конец пика")
        self.btn_smoothtool = QtWidgets.QPushButton(
            load_asset_icon("smooth.svg"), "Сглаживание"
        )
        self.btn_smoothtool.setToolTip(
            "Сглаживание кривых с предпросмотром на основном графике"
        )
        self.btn_derivtool = QtWidgets.QPushButton(
            load_asset_icon("derivative.svg"), "Производная"
        )
        self.btn_derivtool.setToolTip(
            "Настройка и построение 1-й и 2-й производной выбранной кривой"
        )
        for btn in (
            self.btn_shiftsegment,
            self.btn_split,
            self.btn_peaktool,
            self.btn_onsettool,
            self.btn_endtool,
            self.btn_smoothtool,
            self.btn_derivtool,
        ):
            btn.setEnabled(False)
            btn.setIconSize(QtCore.QSize(24, 24))
            btn.setMinimumHeight(36)
            self.toolbar.addWidget(btn)
        self.toolbar.addStretch()
        self.rightpanel.addLayout(self.toolbar, 0, 0)

        self.tab_widget = QtWidgets.QTabWidget()
        tab_peak = QtWidgets.QWidget()
        g_peak = QtWidgets.QGridLayout(tab_peak)
        self.label_T1 = QtWidgets.QLabel("t₁, мин")
        self.label_T2 = QtWidgets.QLabel("t₂, мин")
        self.spinbox_T1 = MySpinBox()
        self.spinbox_T2 = MySpinBox()
        for sb in (self.spinbox_T1, self.spinbox_T2):
            sb.setDecimals(5)
            sb.setMaximum(20000.0)
            sb.setSingleStep(0.1)
        self.combobox_baselinetype = QtWidgets.QComboBox()
        self.combobox_baselinetype.addItems(
            ["Линейная", "Безье", "Сигмоидальная", "Ступенчатая"]
        )
        self.buttonbox_peak = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        configure_dialog_buttons(self.buttonbox_peak, "Применить", "Отмена")
        g_peak.addWidget(self.label_T1, 0, 0)
        g_peak.addWidget(self.label_T2, 0, 1)
        g_peak.addWidget(QtWidgets.QLabel("Вид базовой линии"), 0, 2)
        self.lbl_peak_preview = QtWidgets.QLabel("Превью: —")
        g_peak.addWidget(self.spinbox_T1, 1, 0)
        g_peak.addWidget(self.spinbox_T2, 1, 1)
        g_peak.addWidget(self.combobox_baselinetype, 1, 2)
        g_peak.addWidget(self.lbl_peak_preview, 2, 0, 1, 4)
        g_peak.setColumnStretch(3, 1)
        g_peak.addWidget(self.buttonbox_peak, 3, 0, 1, 4)
        self.tab_widget.addTab(tab_peak, "Peak")

        tab_onset = QtWidgets.QWidget()
        g_onset = QtWidgets.QGridLayout(tab_onset)
        self.lbl_onset_x1 = QtWidgets.QLabel("t₁, мин")
        self.lbl_onset_x2 = QtWidgets.QLabel("t₂, мин")
        self.spinbox_onsettool_T1 = MySpinBox()
        self.spinbox_onsettool_T2 = MySpinBox()
        for sb in (self.spinbox_onsettool_T1, self.spinbox_onsettool_T2):
            sb.setDecimals(5)
            sb.setMaximum(20000.0)
            sb.setSingleStep(0.1)
        self.combobox_onset_method = QtWidgets.QComboBox()
        for m_key, m_lbl in ONSET_METHOD_LABELS.items():
            self.combobox_onset_method.addItem(m_lbl, m_key.value)
        self.spinbox_onset_window = QtWidgets.QSpinBox()
        self.spinbox_onset_window.setRange(0, 201)
        self.spinbox_onset_window.setSpecialValueText("Авто")
        self.spinbox_onset_window.setValue(0)
        self.lbl_onset_hint = QtWidgets.QLabel("")
        self.lbl_onset_hint.setWordWrap(True)
        self.lbl_onset_preview = QtWidgets.QLabel("Превью: —")
        self.buttonbox_onset = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        configure_dialog_buttons(self.buttonbox_onset, "Применить", "Отмена")
        g_onset.addWidget(self.lbl_onset_x1, 0, 0)
        g_onset.addWidget(self.lbl_onset_x2, 0, 1)
        g_onset.addWidget(QtWidgets.QLabel("Метод расчёта:"), 0, 2)
        g_onset.addWidget(QtWidgets.QLabel("Окно (точек):"), 0, 3)
        g_onset.addWidget(self.spinbox_onsettool_T1, 1, 0)
        g_onset.addWidget(self.spinbox_onsettool_T2, 1, 1)
        g_onset.addWidget(self.combobox_onset_method, 1, 2)
        g_onset.addWidget(self.spinbox_onset_window, 1, 3)
        g_onset.addWidget(self.lbl_onset_hint, 2, 0, 1, 5)
        g_onset.addWidget(self.lbl_onset_preview, 3, 0, 1, 5)
        g_onset.setColumnStretch(4, 1)
        g_onset.addWidget(self.buttonbox_onset, 4, 0, 1, 5)
        self.tab_widget.addTab(tab_onset, "Onset")

        tab_split = QtWidgets.QWidget()
        g_split = QtWidgets.QGridLayout(tab_split)
        self.lbl_split_x = QtWidgets.QLabel("t, мин")
        self.spinbox_t = MySpinBox()
        self.spinbox_t.setDecimals(5)
        self.spinbox_t.setMaximum(20000.0)
        self.buttonbox_split = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        configure_dialog_buttons(self.buttonbox_split, "Применить", "Отмена")
        g_split.addWidget(self.lbl_split_x, 0, 0)
        g_split.addWidget(self.spinbox_t, 1, 0)
        g_split.setColumnStretch(1, 1)
        g_split.addWidget(self.buttonbox_split, 2, 0, 1, 2)
        self.tab_widget.addTab(tab_split, "Split")

        tab_smooth = QtWidgets.QWidget()
        g_smooth = QtWidgets.QGridLayout(tab_smooth)
        self.lbl_smooth_target = QtWidgets.QLabel("Кривая: —")
        self.spinbox_smooth_win = QtWidgets.QSpinBox()
        self.spinbox_smooth_win.setRange(0, 5000)
        self.spinbox_smooth_win.setSingleStep(10)
        self.spinbox_smooth_win.setSpecialValueText("Выкл.")
        self.spinbox_smooth_win.setValue(0)
        self.btn_smooth_reset = QtWidgets.QPushButton(
            resolve_ui_icon(
                QtGui.QIcon.ThemeIcon.EditClear,
                QtWidgets.QStyle.StandardPixmap.SP_DialogResetButton,
            ),
            "Сбросить",
        )
        self.buttonbox_smooth = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        configure_dialog_buttons(self.buttonbox_smooth, "Применить", "Отмена")
        g_smooth.addWidget(self.lbl_smooth_target, 0, 0)
        g_smooth.addWidget(QtWidgets.QLabel("Окно сглаживания (точек):"), 0, 1)
        g_smooth.addWidget(self.spinbox_smooth_win, 1, 1)
        g_smooth.addWidget(self.btn_smooth_reset, 1, 2)
        g_smooth.setColumnStretch(3, 1)
        g_smooth.addWidget(self.buttonbox_smooth, 2, 0, 1, 4)
        self.tab_widget.addTab(tab_smooth, "Smooth")

        tab_deriv = QtWidgets.QWidget()
        g_deriv = QtWidgets.QGridLayout(tab_deriv)
        self.lbl_deriv_target = QtWidgets.QLabel("Исходная кривая: —")
        self.combobox_derivative_order = QtWidgets.QComboBox()
        self.combobox_derivative_order.addItems(["1-я (dY/dX)", "2-я (d²Y/dX²)"])
        self.buttonbox_deriv = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        configure_dialog_buttons(self.buttonbox_deriv, "Применить", "Отмена")
        g_deriv.addWidget(self.lbl_deriv_target, 0, 0)
        g_deriv.addWidget(QtWidgets.QLabel("Порядок производной:"), 0, 1)
        g_deriv.addWidget(self.combobox_derivative_order, 1, 1)
        g_deriv.setColumnStretch(2, 1)
        g_deriv.addWidget(self.buttonbox_deriv, 2, 0, 1, 3)
        self.tab_widget.addTab(tab_deriv, "Derivative")

        tab_shift = QtWidgets.QWidget()
        g_shift = QtWidgets.QGridLayout(tab_shift)
        self.lbl_shift_target = QtWidgets.QLabel("Кривая: —")
        self.spinbox_shift_dy = QtWidgets.QDoubleSpinBox()
        self.spinbox_shift_dy.setRange(-1e6, 1e6)
        self.spinbox_shift_dy.setDecimals(4)
        self.spinbox_shift_dy.setSingleStep(0.1)
        self.lbl_shift_unit = QtWidgets.QLabel("")
        self.btn_shift_reset = QtWidgets.QPushButton("Сбросить сдвиг")
        self.buttonbox_shift = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        configure_dialog_buttons(self.buttonbox_shift, "Применить", "Отмена")
        g_shift.addWidget(self.lbl_shift_target, 0, 0)
        g_shift.addWidget(QtWidgets.QLabel("Сдвиг ΔY:"), 0, 1)
        g_shift.addWidget(self.spinbox_shift_dy, 1, 1)
        g_shift.addWidget(self.lbl_shift_unit, 1, 2)
        g_shift.addWidget(self.btn_shift_reset, 1, 3)
        g_shift.setColumnStretch(4, 1)
        g_shift.addWidget(self.buttonbox_shift, 2, 0, 1, 5)
        self.tab_widget.addTab(tab_shift, "Shift")
        self.plot_stack = QtWidgets.QStackedWidget()
        self.empty_state = EmptyStateWidget(self)
        plot_page = QtWidgets.QWidget()
        plot_page_layout = QtWidgets.QVBoxLayout(plot_page)
        plot_page_layout.setContentsMargins(0, 0, 0, 0)
        plot_page_layout.addWidget(self.tab_widget)
        self.plotLayout = QtWidgets.QVBoxLayout()
        plot_page_layout.addLayout(self.plotLayout, 1)
        self.plot_stack.addWidget(self.empty_state)
        self.plot_stack.addWidget(plot_page)
        self.plot_stack.setCurrentIndex(0)
        self.rightpanel.addWidget(self.plot_stack, 3, 0)
        self.rightpanel.setRowStretch(3, 1)
        self.main_splitter.addWidget(right_container)
        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setSizes([290, 734])

        st = QtWidgets.QStyle.StandardPixmap
        ti = QtGui.QIcon.ThemeIcon
        menubar = self.menuBar()
        menubar.clear()
        self.menu_file = menubar.addMenu("Файл")
        self.action_open = QtGui.QAction(
            resolve_ui_icon(ti.DocumentOpen, st.SP_DialogOpenButton),
            "Открыть...",
            self,
        )
        self.action_open.setShortcut(QtGui.QKeySequence.StandardKey.Open)
        self.menu_import = QtWidgets.QMenu("Импорт", self)
        self.menu_import.setIcon(resolve_ui_icon(ti.FolderOpen, st.SP_DirOpenIcon))
        self.action_netzsch = QtGui.QAction(
            resolve_ui_icon(ti.DocumentNew, st.SP_FileIcon),
            "Netzsch ANSI TXT",
            self,
        )
        self.action_setaram = QtGui.QAction(
            resolve_ui_icon(ti.DocumentNew, st.SP_FileIcon),
            "Setaram ANSI TXT",
            self,
        )
        self.action_max6675 = QtGui.QAction(
            resolve_ui_icon(ti.DocumentNew, st.SP_FileIcon),
            "MAX6675 CSV",
            self,
        )
        self.menu_import.addAction(self.action_netzsch)
        self.menu_import.addAction(self.action_setaram)
        self.menu_import.addAction(self.action_max6675)
        self.action_close = QtGui.QAction(
            resolve_ui_icon(ti.WindowClose, st.SP_DialogCloseButton),
            "Закрыть файл",
            self,
        )
        self.action_close.setShortcut(QtGui.QKeySequence.StandardKey.Close)
        self.action_close.setEnabled(False)
        self.menu_file.addAction(self.action_open)
        self.menu_file.addMenu(self.menu_import)
        self.menu_file.addAction(self.action_close)

        self.menu_edit = menubar.addMenu("Правка")
        self.action_undo = QtGui.QAction(
            resolve_ui_icon(ti.EditUndo, st.SP_ArrowBack),
            "Отменить",
            self,
        )
        self.action_undo.setShortcut(QtGui.QKeySequence.StandardKey.Undo)
        self.action_undo.setEnabled(False)
        self.action_redo = QtGui.QAction(
            resolve_ui_icon(ti.EditRedo, st.SP_ArrowForward),
            "Повторить",
            self,
        )
        self.action_redo.setShortcut(QtGui.QKeySequence.StandardKey.Redo)
        self.action_redo.setEnabled(False)
        self.menu_edit.addAction(self.action_undo)
        self.menu_edit.addAction(self.action_redo)

        self.menu_tools = menubar.addMenu("Инструменты")

        self.menu_settings = menubar.addMenu("Настройки")
        self.action_config = QtGui.QAction(
            resolve_ui_icon(ti.DocumentPageSetup, st.SP_FileDialogDetailedView),
            "Параметры отображения",
            self,
        )
        self.menu_settings.addAction(self.action_config)

        self.menu_help = menubar.addMenu("Справка")
        self.action_docs = QtGui.QAction(
            resolve_ui_icon(ti.HelpFaq, st.SP_DialogHelpButton),
            "Руководство пользователя (F1)",
            self,
        )
        self.action_docs.setShortcut(QtGui.QKeySequence("F1"))
        self.action_docs.triggered.connect(
            lambda: show_fusion_docs(
                app_title="Fusion Analysis",
                package_name="fusion_analysis",
                icon_bg_color=ANALYSIS_ICON_BG,
                parent=self,
            )
        )
        self.action_license = QtGui.QAction(
            resolve_ui_icon(ti.DialogInformation, st.SP_MessageBoxInformation),
            "Лицензия GNU GPL v3.0",
            self,
        )
        self.action_license.triggered.connect(
            lambda: show_fusion_license(
                app_title="Fusion Analysis",
                icon_bg_color=ANALYSIS_ICON_BG,
                parent=self,
            )
        )
        self.action_logs = QtGui.QAction(
            resolve_ui_icon(ti.EditFind, st.SP_FileDialogInfoView),
            "Журнал работы (логи) (F12)",
            self,
        )
        self.action_logs.setShortcut(QtGui.QKeySequence("F12"))
        self.action_logs.triggered.connect(
            lambda: show_fusion_logs(
                app_title="Fusion Analysis",
                appdata_path=APPDATA_PATH,
                icon_bg_color=ANALYSIS_ICON_BG,
                parent=self,
            )
        )
        self.action_about = QtGui.QAction(
            resolve_ui_icon(ti.HelpAbout, st.SP_MessageBoxInformation),
            "О программе",
            self,
        )
        self.menu_help.addAction(self.action_docs)
        self.menu_help.addAction(self.action_license)
        self.menu_help.addAction(self.action_logs)
        self.menu_help.addSeparator()
        self.menu_help.addAction(self.action_about)

    def update_selector_labels(self, xaxis: str) -> None:
        unit = ""
        plotter = getattr(self, "plotter", None)
        if plotter is not None:
            unit = str(plotter.get_units(xaxis))
        if xaxis == "Time":
            l1, l2 = "t₁, мин", "t₂, мин"
        elif xaxis == "Temp.":
            l1, l2 = "T₁, °C", "T₂, °C"
        elif xaxis == "Mass":
            u_m = unit or "%"
            l1, l2 = f"m₁, {u_m}", f"m₂, {u_m}"
        elif xaxis == "EMF":
            u_e = unit or "мВ"
            l1, l2 = f"E₁, {u_e}", f"E₂, {u_e}"
        else:
            suffix = f", {unit}" if unit else ""
            l1, l2 = f"X₁{suffix}", f"X₂{suffix}"
        self.label_T1.setText(l1)
        self.label_T2.setText(l2)
        self.lbl_onset_x1.setText(l1)
        self.lbl_onset_x2.setText(l2)
