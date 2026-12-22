from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtMultimediaWidgets import QGraphicsVideoItem

from fusion_analysis.calibration_info import format_tract_compact_rows
from fusion_analysis.video_overlay.models import (
    AlignedInfo,
    MeasurementSummaryInfo,
    OverlapStatus,
    RectangleGeometry,
    VideoInfo,
)

if TYPE_CHECKING:
    from fusion_analysis.video_overlay.timeline import AlignedData

OVERLAP_STATUS_LABELS: dict[OverlapStatus, str] = {
    OverlapStatus.FULL: "Полное",
    OverlapStatus.PARTIAL: "Частичное",
    OverlapStatus.NONE: "Отсутствует",
}


class AspectRatioLabel(QtWidgets.QLabel):
    """Виджет предпросмотра кадра с сохранением пропорций видео."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._aspect_ratio: float = 16.0 / 9.0
        self._original_pixmap: QtGui.QPixmap | None = None
        self.setMinimumSize(200, 120)
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Expanding,
        )

    def set_aspect_ratio(self, width: int, height: int) -> None:
        if height > 0:
            self._aspect_ratio = width / height
        self.updateGeometry()

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        if self._aspect_ratio > 0:
            return int(width / self._aspect_ratio)
        return super().heightForWidth(width)

    def sizeHint(self) -> QtCore.QSize:
        w = self.width()
        return QtCore.QSize(w, self.heightForWidth(w))

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_scaled_pixmap()

    def setPixmap(self, pixmap: QtGui.QPixmap | QtGui.QImage) -> None:  # type: ignore[override]
        if isinstance(pixmap, QtGui.QImage):
            pixmap = QtGui.QPixmap.fromImage(pixmap)
        self._original_pixmap = pixmap
        self._update_scaled_pixmap()

    def _update_scaled_pixmap(self) -> None:
        if self._original_pixmap is None:
            return
        scaled = self._original_pixmap.scaled(
            self.size(),
            QtCore.Qt.AspectRatioMode.KeepAspectRatio,
            QtCore.Qt.TransformationMode.SmoothTransformation,
        )
        super().setPixmap(scaled)
        self.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)


class VideoPlayerView(QtWidgets.QGraphicsView):
    """Аппаратно-ускоренный видеоэкран на базе QGraphicsVideoItem с поддержкой кадрирования на сцене."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._scene = QtWidgets.QGraphicsScene(self)
        self.setScene(self._scene)
        self.setBackgroundBrush(QtGui.QBrush(QtGui.QColor(0, 0, 0)))
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setRenderHints(
            QtGui.QPainter.RenderHint.Antialiasing
            | QtGui.QPainter.RenderHint.SmoothPixmapTransform
        )
        self.setMinimumSize(200, 120)
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Expanding,
        )

        self._clip_item = QtWidgets.QGraphicsRectItem()
        self._clip_item.setPen(QtCore.Qt.PenStyle.NoPen)
        self._clip_item.setFlag(
            QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemClipsChildrenToShape,
            True,
        )
        self._scene.addItem(self._clip_item)

        self.video_item = QGraphicsVideoItem(self._clip_item)
        self.export_pixmap_item = QtWidgets.QGraphicsPixmapItem()
        self.export_pixmap_item.setVisible(False)
        self._scene.addItem(self.export_pixmap_item)

        self._full_w: int = 1920
        self._full_h: int = 1080
        self._crop_rect: RectangleGeometry | None = None
        self._update_scene_crop()

    def set_video_geometry(
        self,
        full_w: int,
        full_h: int,
        crop_rect: RectangleGeometry | None = None,
    ) -> None:
        self._full_w = max(20, int(full_w))
        self._full_h = max(20, int(full_h))
        self._crop_rect = crop_rect
        self._update_scene_crop()

    def _target_scene_rect(self) -> QtCore.QRectF:
        if self._crop_rect is not None:
            r = self._crop_rect
            return QtCore.QRectF(float(r.x), float(r.y), float(r.w), float(r.h))
        return QtCore.QRectF(0.0, 0.0, float(self._full_w), float(self._full_h))

    def _update_scene_crop(self) -> None:
        self.video_item.setPos(0.0, 0.0)
        self.video_item.setSize(QtCore.QSizeF(float(self._full_w), float(self._full_h)))
        target = self._target_scene_rect()
        self._clip_item.setRect(target)
        self._scene.setSceneRect(target)
        self.fitInView(target, QtCore.Qt.AspectRatioMode.KeepAspectRatio)

    def show_export_pixmap(self, pixmap: QtGui.QPixmap) -> None:
        self._clip_item.setVisible(False)
        self.export_pixmap_item.setPixmap(pixmap)
        self.export_pixmap_item.setPos(0.0, 0.0)
        self.export_pixmap_item.setVisible(True)
        rect = QtCore.QRectF(0.0, 0.0, float(pixmap.width()), float(pixmap.height()))
        self._scene.setSceneRect(rect)
        self.fitInView(rect, QtCore.Qt.AspectRatioMode.KeepAspectRatio)

    def clear_export_pixmap(self) -> None:
        self.export_pixmap_item.setVisible(False)
        self._clip_item.setVisible(True)
        self._update_scene_crop()

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        if self.export_pixmap_item.isVisible():
            pm = self.export_pixmap_item.pixmap()
            if not pm.isNull():
                self.fitInView(
                    QtCore.QRectF(0.0, 0.0, float(pm.width()), float(pm.height())),
                    QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                )
        else:
            self.fitInView(
                self._target_scene_rect(),
                QtCore.Qt.AspectRatioMode.KeepAspectRatio,
            )


class InfoPanel(QtWidgets.QGroupBox):
    def __init__(
        self,
        title: str,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(title, parent)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        self.warning_label = QtWidgets.QLabel()
        self.warning_label.setStyleSheet("color: #cc7700; font-weight: bold;")
        self.warning_label.setWordWrap(True)
        self.warning_label.setMaximumHeight(80)
        self.warning_label.hide()
        layout.addWidget(self.warning_label)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)

        self.content = QtWidgets.QWidget()
        self.form = QtWidgets.QFormLayout(self.content)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setSpacing(3)
        scroll.setWidget(self.content)
        layout.addWidget(scroll)

    def set_warning(self, text: str | None) -> None:
        if text:
            self.warning_label.setText(f"⚠ {text}")
            self.warning_label.show()
        else:
            self.warning_label.hide()

    def set_rows(self, rows: list[tuple[str, str]]) -> None:
        while self.form.rowCount():
            self.form.removeRow(0)
        for key, value in rows:
            val_label = QtWidgets.QLabel(value)
            val_label.setWordWrap(True)
            val_label.setTextInteractionFlags(
                QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
            )
            self.form.addRow(key, val_label)


class SessionInfoWidget(QtWidgets.QWidget):
    """Трёхпанельная сводка состояния сессии видео-оверлея."""

    tract_details_requested = QtCore.Signal()

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.panel_measurement = InfoPanel("Данные измерения")
        self.btn_tract_details = QtWidgets.QPushButton("Термопара и калибровка")
        self.btn_tract_details.setEnabled(False)
        self.btn_tract_details.clicked.connect(self.tract_details_requested.emit)
        meas_layout = self.panel_measurement.layout()
        if meas_layout is not None:
            meas_layout.addWidget(self.btn_tract_details)
        self.panel_video = InfoPanel("Видеопоток")
        self.panel_aligned = InfoPanel("Синхронизация VFR")

        layout.addWidget(self.panel_measurement, 1)
        layout.addWidget(self.panel_video, 1)
        layout.addWidget(self.panel_aligned, 1)

    def set_measurement_info(self, info: MeasurementSummaryInfo | None) -> None:
        if info is None:
            self.panel_measurement.set_rows([("Статус", "Данные не загружены")])
            self.panel_measurement.set_warning(None)
            self.btn_tract_details.setEnabled(False)
            return
        rows = [
            ("Формат", f"{info.source_format} (v{info.version})"),
            ("Файл", str(info.path.name)),
            ("Образец", info.sample or "—"),
            ("Оператор", info.operator or "—"),
            ("Точек", str(info.points)),
            (
                "Диапазон t (мин)",
                f"{info.t_min_sec / 60.0:.2f} — {info.t_max_sec / 60.0:.2f}",
            ),
            ("Длительность (мин)", f"{info.duration_sec / 60.0:.2f}"),
            (
                "Диапазон ЭДС (мВ)",
                "—"
                if info.emf_min is None
                else f"{info.emf_min:.3f} — {info.emf_max:.3f}",
            ),
            (
                "Диапазон T (°C)",
                "—"
                if info.temp_min is None
                else f"{info.temp_min:.1f} — {info.temp_max:.1f}",
            ),
        ]
        warn_text: str | None = None
        if info.tract_summary is not None:
            rows.extend(format_tract_compact_rows(info.tract_summary))
            warn_text = info.tract_summary.extrapolation_warning or None
            self.btn_tract_details.setEnabled(True)
        else:
            self.btn_tract_details.setEnabled(False)
        self.panel_measurement.set_warning(warn_text)
        self.panel_measurement.set_rows(rows)

    def set_video_info(self, info: VideoInfo | None) -> None:
        if info is None:
            self.panel_video.set_rows([("Статус", "Видео не загружено")])
            self.panel_video.set_warning(None)
            return
        crop_str = (
            f"{info.crop_rect.x}, {info.crop_rect.y}, {info.crop_rect.w}×{info.crop_rect.h}"
            if info.crop_rect
            else "—"
        )
        real_fps = "—" if info.real_fps is None else f"{info.real_fps:.2f}"
        rows = [
            ("Файл", str(info.path.name)),
            ("Входной размер", f"{info.input_width} × {info.input_height}"),
            ("Выходной размер", f"{info.output_width} × {info.output_height}"),
            ("Кадрирование", crop_str),
            ("Номинальный FPS", f"{info.fps_nominal:.2f}"),
            ("Реальный FPS (VFR)", real_fps),
            ("Всего кадров", str(info.total_frames)),
            ("Длительность (с)", f"{info.duration_sec:.2f}"),
            ("Кодек", info.codec_name or "—"),
        ]
        if info.kept_frames is not None:
            rows.extend(
                [
                    ("Кадров в пересечении", str(info.kept_frames)),
                    ("Обрезано в начале", str(info.trimmed_start_frames)),
                    ("Обрезано в конце", str(info.trimmed_end_frames)),
                ]
            )
        self.panel_video.set_warning(None)
        self.panel_video.set_rows(rows)

    def set_aligned_info(self, info: AlignedInfo | None) -> None:
        if info is None:
            self.panel_aligned.set_rows([("Статус", "Ожидание данных и видео")])
            self.panel_aligned.set_warning(None)
            return
        if info.overlap_status is OverlapStatus.NONE:
            self.panel_aligned.set_warning(
                info.error_message or "Нет пересечения по времени!"
            )
        elif info.overlap_status is OverlapStatus.PARTIAL:
            parts: list[str] = []
            if info.video_trimmed_at_start:
                parts.append(
                    f"Обрезка видео в начале ({info.trimmed_start_frames} кадр.)"
                )
            if info.video_trimmed_at_end:
                parts.append(f"Обрезка видео в конце ({info.trimmed_end_frames} кадр.)")
            self.panel_aligned.set_warning("\n".join(parts) if parts else None)
        else:
            self.panel_aligned.set_warning(None)

        fps_str = "—" if info.real_fps is None else f"{info.real_fps:.2f}"
        self.panel_aligned.set_rows(
            [
                (
                    "Пересечение",
                    OVERLAP_STATUS_LABELS.get(
                        info.overlap_status, str(info.overlap_status)
                    ),
                ),
                ("Сопоставлено кадров", str(info.points)),
                ("Интервал (с)", f"{info.t_min_sec:.2f} — {info.t_max_sec:.2f}"),
                ("Реальный FPS", fps_str),
                ("Температура", "Да" if info.temp_available else "Нет"),
                ("Скорость dT/dt", "Да" if info.speed_available else "Нет"),
            ]
        )


class LiveSyncPlotWidget(QtWidgets.QWidget):
    """Встроенный график термограммы на PyQtGraph с бегущим маркером кадра."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.aligned: AlignedData | None = None
        self.current_idx: int = 0
        self._x_arr: np.ndarray = np.array([], dtype=float)
        self._y_arr: np.ndarray = np.array([], dtype=float)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        top_row = QtWidgets.QHBoxLayout()
        top_row.addWidget(QtWidgets.QLabel("График синхронизации:"))
        self.cb_mode = QtWidgets.QComboBox()
        self.cb_mode.addItems(
            [
                "Температура T (°C)",
                "Скорость нагрева dT/dt (°C/с)",
                "Сигнал ЭДС (мВ)",
            ]
        )
        self.cb_mode.currentIndexChanged.connect(self._replot_curve)
        top_row.addWidget(self.cb_mode, 1)
        self.lbl_coords = QtWidgets.QLabel("t=—, y=—")
        self.lbl_coords.setStyleSheet("font-family: Consolas, monospace;")
        top_row.addWidget(self.lbl_coords)
        layout.addLayout(top_row)

        self.plot_widget = pg.PlotWidget()
        self.plot_widget.setMinimumHeight(160)
        self.plot_widget.showGrid(x=True, y=True, alpha=0.3)
        self.plot_widget.setLabel("bottom", "Время, мин")
        self.curve_line = self.plot_widget.plot(
            [], [], pen=pg.mkPen("#0284C7", width=1.8)
        )
        self.cursor_vline = pg.InfiniteLine(
            pos=0.0,
            angle=90,
            pen=pg.mkPen("#EF4444", width=1.4, style=QtCore.Qt.PenStyle.DashLine),
        )
        self.plot_widget.addItem(self.cursor_vline)
        self.cursor_dot = pg.ScatterPlotItem(
            size=8, brush=pg.mkBrush("#EF4444"), pen=pg.mkPen(None)
        )
        self.plot_widget.addItem(self.cursor_dot)
        self.plot_widget.scene().sigMouseMoved.connect(self._on_mouse_moved)
        layout.addWidget(self.plot_widget, 1)

        style_hints = QtGui.QGuiApplication.styleHints()
        style_hints.colorSchemeChanged.connect(self._apply_theme)
        self._apply_theme(style_hints.colorScheme())

    def _apply_theme(self, scheme: QtCore.Qt.ColorScheme) -> None:
        is_dark = scheme == QtCore.Qt.ColorScheme.Dark
        self.plot_widget.setBackground("#0F172A" if is_dark else "#FFFFFF")
        fg = "#CBD5E1" if is_dark else "#1E293B"
        p_item = self.plot_widget.getPlotItem()
        if p_item is not None:
            for ax_name in ("bottom", "left"):
                ax = p_item.getAxis(ax_name)
                ax.setPen(fg)
                ax.setTextPen(fg)

    def set_aligned_data(self, aligned: AlignedData | None) -> None:
        self.aligned = aligned
        self.current_idx = 0
        self._replot_curve()

    def _replot_curve(self) -> None:
        if self.aligned is None or len(self.aligned.timestamps) == 0:
            self._x_arr = np.array([], dtype=float)
            self._y_arr = np.array([], dtype=float)
            self.curve_line.setData([], [])
            self.cursor_dot.setData([], [])
            return

        self._x_arr = self.aligned.timestamps / 60.0
        mode_idx = self.cb_mode.currentIndex()
        if mode_idx == 0 and self.aligned.temp is not None:
            self._y_arr = self.aligned.temp
            ylabel = "T, °C"
        elif mode_idx == 1 and self.aligned.speed is not None:
            self._y_arr = self.aligned.speed
            ylabel = "dT/dt, °C/с"
        else:
            self._y_arr = self.aligned.emf
            ylabel = "ЭДС, мВ"

        self.plot_widget.setLabel("left", ylabel)
        self.curve_line.setData(self._x_arr, self._y_arr, skipFiniteCheck=True)
        self.plot_widget.enableAutoRange()
        self.set_cursor_index(self.current_idx)

    def set_cursor_index(self, idx: int) -> None:
        self.current_idx = idx
        if len(self._x_arr) == 0 or idx < 0 or idx >= len(self._x_arr):
            return
        cur_x = float(self._x_arr[idx])
        cur_y = float(self._y_arr[idx])
        self.cursor_vline.setPos(cur_x)
        self.cursor_dot.setData([cur_x], [cur_y])

    def _on_mouse_moved(self, scene_pos: QtCore.QPointF) -> None:
        p_item = self.plot_widget.getPlotItem()
        if p_item is not None and p_item.vb.sceneBoundingRect().contains(scene_pos):
            pt = p_item.vb.mapSceneToView(scene_pos)
            self.lbl_coords.setText(f"t={pt.x():.2f} мин, y={pt.y():.2f}")
