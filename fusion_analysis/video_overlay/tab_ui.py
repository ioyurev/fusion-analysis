from __future__ import annotations

from fusion_common import resolve_ui_icon
from PySide6 import QtCore, QtGui, QtWidgets

from fusion_analysis.video_overlay.widgets import (
    LiveSyncPlotWidget,
    SessionInfoWidget,
    VideoPlayerView,
)


class VideoOverlayTabUi(QtWidgets.QWidget):
    """Базовый каркас виджетов и адаптивной темы вкладки видео-оверлея ВТА."""

    def build_ui(self) -> None:
        main_grid = QtWidgets.QGridLayout(self)
        main_grid.setContentsMargins(6, 6, 6, 6)
        main_grid.setSpacing(8)

        ctrl_box = QtWidgets.QWidget()
        ctrl_layout = QtWidgets.QVBoxLayout(ctrl_box)
        ctrl_layout.setContentsMargins(0, 0, 0, 0)

        st = QtWidgets.QStyle.StandardPixmap
        ti = QtGui.QIcon.ThemeIcon
        data_row = QtWidgets.QHBoxLayout()
        self.btn_data = QtWidgets.QPushButton(
            resolve_ui_icon(ti.DocumentOpen, st.SP_DialogOpenButton),
            "Выбрать файл измерения",
        )
        self.edit_data = QtWidgets.QLineEdit()
        self.edit_data.setReadOnly(True)
        data_row.addWidget(self.btn_data)
        data_row.addWidget(self.edit_data, 1)
        ctrl_layout.addLayout(data_row)

        vid_row = QtWidgets.QHBoxLayout()
        self.btn_video = QtWidgets.QPushButton(
            resolve_ui_icon(ti.CameraVideo, st.SP_DirOpenIcon),
            "Выбрать видеофайл",
        )
        self.edit_video = QtWidgets.QLineEdit()
        self.edit_video.setReadOnly(True)
        vid_row.addWidget(self.btn_video)
        vid_row.addWidget(self.edit_video, 1)
        ctrl_layout.addLayout(vid_row)

        tools_row = QtWidgets.QHBoxLayout()
        self.btn_crop = QtWidgets.QPushButton(
            resolve_ui_icon(ti.InsertImage, st.SP_FileDialogContentsView),
            "Кадрировать",
        )
        self.btn_crop.setEnabled(False)
        self.btn_reset_crop = QtWidgets.QPushButton(
            resolve_ui_icon(ti.ViewRestore, st.SP_DialogResetButton),
            "Сбросить кадрирование",
        )
        self.btn_reset_crop.setEnabled(False)
        self.btn_settings = QtWidgets.QPushButton(
            resolve_ui_icon(ti.DocumentProperties, st.SP_FileDialogDetailedView),
            "Настройки экспорта оверлея",
        )
        for b in (self.btn_crop, self.btn_reset_crop, self.btn_settings):
            tools_row.addWidget(b)
        ctrl_layout.addLayout(tools_row)

        self.cb_excel = QtWidgets.QCheckBox(
            "Экспортировать таблицу данных со встроенным графиком в .xlsx"
        )
        self.cb_excel.setChecked(True)
        ctrl_layout.addWidget(self.cb_excel)

        export_row = QtWidgets.QHBoxLayout()
        self.btn_export = QtWidgets.QPushButton(
            resolve_ui_icon(ti.DocumentSaveAs, st.SP_DialogSaveButton),
            "Экспорт видео с наложенным оверлеем (.mp4)",
        )
        self.btn_export.setEnabled(False)
        self.btn_cancel_export = QtWidgets.QPushButton(
            resolve_ui_icon(ti.ProcessStop, st.SP_BrowserStop),
            "Отменить экспорт",
        )
        self.btn_cancel_export.setEnabled(False)
        export_row.addWidget(self.btn_export, 1)
        export_row.addWidget(self.btn_cancel_export)
        ctrl_layout.addLayout(export_row)

        self.sync_plot = LiveSyncPlotWidget(self)
        ctrl_layout.addWidget(self.sync_plot, 1)

        self.lbl_eta = QtWidgets.QLabel("Готово к работе")
        ctrl_layout.addWidget(self.lbl_eta)
        self.progressbar = QtWidgets.QProgressBar()
        self.progressbar.setValue(0)
        ctrl_layout.addWidget(self.progressbar)
        main_grid.addWidget(ctrl_box, 0, 0)

        preview_box = QtWidgets.QWidget()
        preview_layout = QtWidgets.QVBoxLayout(preview_box)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.setSpacing(4)

        self.lbl_telemetry = QtWidgets.QLabel(
            "Кадр: — | t: 0.00 мин | T: — °C | E: — мВ | dT/dt: — °C/с"
        )
        self.lbl_telemetry.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        style_hints = QtGui.QGuiApplication.styleHints()
        style_hints.colorSchemeChanged.connect(self._apply_telemetry_theme)
        self._apply_telemetry_theme(style_hints.colorScheme())
        preview_layout.addWidget(self.lbl_telemetry)

        self.video_preview = VideoPlayerView(self)
        preview_layout.addWidget(self.video_preview, 1)

        transport_row = QtWidgets.QHBoxLayout()
        self.btn_prev_frame = QtWidgets.QPushButton(
            resolve_ui_icon(ti.MediaSkipBackward, st.SP_MediaSkipBackward),
            "-1",
        )
        self.btn_prev_frame.setFixedWidth(58)
        self.btn_prev_frame.setEnabled(False)
        self.btn_play = QtWidgets.QPushButton(
            resolve_ui_icon(ti.MediaPlaybackStart, st.SP_MediaPlay),
            "Пуск",
        )
        self.btn_play.setFixedWidth(88)
        self.btn_play.setEnabled(False)
        self.btn_next_frame = QtWidgets.QPushButton(
            resolve_ui_icon(ti.MediaSkipForward, st.SP_MediaSkipForward),
            "+1",
        )
        self.btn_next_frame.setFixedWidth(58)
        self.btn_next_frame.setEnabled(False)

        self.cb_play_speed = QtWidgets.QComboBox()
        for spd_label, spd_mult in (
            ("0.5x", 0.5),
            ("1.0x", 1.0),
            ("2.0x", 2.0),
            ("5.0x", 5.0),
            ("10.0x", 10.0),
        ):
            self.cb_play_speed.addItem(spd_label, spd_mult)
        self.cb_play_speed.setCurrentIndex(1)

        self.slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.setEnabled(False)

        transport_row.addWidget(self.btn_prev_frame)
        transport_row.addWidget(self.btn_play)
        transport_row.addWidget(self.btn_next_frame)
        transport_row.addWidget(self.cb_play_speed)
        transport_row.addWidget(self.slider, 1)
        preview_layout.addLayout(transport_row)
        main_grid.addWidget(preview_box, 0, 1)

        self.session_info = SessionInfoWidget()
        self.session_info.setMinimumHeight(175)
        main_grid.addWidget(self.session_info, 1, 0, 1, 2)

        main_grid.setRowStretch(0, 3)
        main_grid.setRowStretch(1, 1)
        main_grid.setColumnStretch(0, 1)
        main_grid.setColumnStretch(1, 1)

    def _apply_telemetry_theme(self, scheme: QtCore.Qt.ColorScheme) -> None:
        if scheme == QtCore.Qt.ColorScheme.Dark:
            css = (
                "background-color: #1e293b; color: #facc15; font-family: Consolas; "
                "font-size: 13px; font-weight: bold; padding: 6px; border-radius: 4px;"
            )
        else:
            css = (
                "background-color: #f1f5f9; color: #0f172a; border: 1px solid #cbd5e1; "
                "font-family: Consolas; font-size: 13px; font-weight: bold; "
                "padding: 6px; border-radius: 4px;"
            )
        self.lbl_telemetry.setStyleSheet(css)
