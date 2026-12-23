from __future__ import annotations

import os
from typing import TYPE_CHECKING, NamedTuple

import cv2
import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from fusion_analysis.helpers import configure_dialog_buttons
from fusion_analysis.video_overlay.ffmpeg_pipe import (
    VideoContext,
    get_available_codecs,
)
from fusion_analysis.video_overlay.frame_drawing import CVFrame
from fusion_analysis.video_overlay.models import RectangleGeometry, overlay_config
from fusion_analysis.video_overlay.widgets import AspectRatioLabel

if TYPE_CHECKING:
    from pathlib import Path


class _DisplayGeometry(NamedTuple):
    off_x: float
    off_y: float
    scale: float


class _VideoPoint(NamedTuple):
    x: int
    y: int


class InteractiveCropLabel(AspectRatioLabel):
    """Интерактивный холст кадрирования с перемещением рамки и 8 маркерами изменения размера мышью."""

    crop_changed = QtCore.Signal(object)

    def __init__(
        self,
        vid_w: int,
        vid_h: int,
        initial_rect: RectangleGeometry,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._vid_w = max(20, int(vid_w))
        self._vid_h = max(20, int(vid_h))
        self._crop_rect = initial_rect.safe_bound(self._vid_w, self._vid_h)
        self._raw_frame: np.ndarray | None = None
        self._drag_mode: str = ""
        self._drag_start_vid: _VideoPoint = _VideoPoint(0, 0)
        self._drag_start_rect: RectangleGeometry = self._crop_rect
        self.setMouseTracking(True)
        self.set_aspect_ratio(self._vid_w, self._vid_h)

    @property
    def crop_rect(self) -> RectangleGeometry:
        return self._crop_rect

    def set_crop_rect(self, rect: RectangleGeometry, emit_signal: bool = False) -> None:
        self._crop_rect = rect.safe_bound(self._vid_w, self._vid_h)
        self._redraw_overlay()
        if emit_signal:
            self.crop_changed.emit(self._crop_rect)

    def set_raw_frame(self, frame: np.ndarray | None) -> None:
        self._raw_frame = frame.copy() if frame is not None else None
        self._redraw_overlay()

    def _display_geometry(self) -> _DisplayGeometry:
        w_lbl = float(max(1, self.width()))
        h_lbl = float(max(1, self.height()))
        scale = min(w_lbl / self._vid_w, h_lbl / self._vid_h)
        disp_w = self._vid_w * scale
        disp_h = self._vid_h * scale
        off_x = 0.5 * (w_lbl - disp_w)
        off_y = 0.5 * (h_lbl - disp_h)
        return _DisplayGeometry(off_x=off_x, off_y=off_y, scale=scale)

    def _widget_to_video(self, pos: QtCore.QPointF) -> _VideoPoint:
        geom = self._display_geometry()
        vx = round((pos.x() - geom.off_x) / max(1e-6, geom.scale))
        vy = round((pos.y() - geom.off_y) / max(1e-6, geom.scale))
        return _VideoPoint(
            x=max(0, min(self._vid_w, vx)),
            y=max(0, min(self._vid_h, vy)),
        )

    def _hit_test_mode(self, pos: QtCore.QPointF) -> str:
        geom = self._display_geometry()
        r = self._crop_rect
        x1 = geom.off_x + r.x * geom.scale
        y1 = geom.off_y + r.y * geom.scale
        x2 = geom.off_x + (r.x + r.w) * geom.scale
        y2 = geom.off_y + (r.y + r.h) * geom.scale
        px, py = pos.x(), pos.y()
        tol = 10.0

        near_l = abs(px - x1) <= tol and (y1 - tol <= py <= y2 + tol)
        near_r = abs(px - x2) <= tol and (y1 - tol <= py <= y2 + tol)
        near_t = abs(py - y1) <= tol and (x1 - tol <= px <= x2 + tol)
        near_b = abs(py - y2) <= tol and (x1 - tol <= px <= x2 + tol)

        if near_t and near_l:
            return "tl"
        if near_t and near_r:
            return "tr"
        if near_b and near_l:
            return "bl"
        if near_b and near_r:
            return "br"
        if near_l:
            return "l"
        if near_r:
            return "r"
        if near_t:
            return "t"
        if near_b:
            return "b"
        if x1 < px < x2 and y1 < py < y2:
            return "move"
        return "new"

    def _update_cursor_for_mode(self, mode: str) -> None:
        cs = QtCore.Qt.CursorShape
        cursor_map = {
            "tl": cs.SizeFDiagCursor,
            "br": cs.SizeFDiagCursor,
            "tr": cs.SizeBDiagCursor,
            "bl": cs.SizeBDiagCursor,
            "l": cs.SizeHorCursor,
            "r": cs.SizeHorCursor,
            "t": cs.SizeVerCursor,
            "b": cs.SizeVerCursor,
            "move": cs.SizeAllCursor,
            "new": cs.CrossCursor,
        }
        self.setCursor(cursor_map.get(mode, cs.ArrowCursor))

    def mousePressEvent(self, ev: QtGui.QMouseEvent) -> None:
        if ev.button() == QtCore.Qt.MouseButton.LeftButton:
            self._drag_mode = self._hit_test_mode(ev.position())
            self._drag_start_vid = self._widget_to_video(ev.position())
            self._drag_start_rect = self._crop_rect
            self._update_cursor_for_mode(self._drag_mode)
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev: QtGui.QMouseEvent) -> None:
        if not self._drag_mode:
            self._update_cursor_for_mode(self._hit_test_mode(ev.position()))
            super().mouseMoveEvent(ev)
            return

        pt = self._widget_to_video(ev.position())
        vx, vy = pt.x, pt.y
        sx0, sy0 = self._drag_start_vid.x, self._drag_start_vid.y
        dx = vx - sx0
        dy = vy - sy0
        r0 = self._drag_start_rect
        x1, y1, x2, y2 = r0.x, r0.y, r0.x + r0.w, r0.y + r0.h

        if self._drag_mode == "move":
            nx = max(0, min(self._vid_w - r0.w, r0.x + dx))
            ny = max(0, min(self._vid_h - r0.h, r0.y + dy))
            new_r = RectangleGeometry(nx, ny, r0.w, r0.h)
        elif self._drag_mode == "new":
            nx1, nx2 = min(sx0, vx), max(sx0, vx)
            ny1, ny2 = min(sy0, vy), max(sy0, vy)
            new_r = RectangleGeometry(nx1, ny1, max(20, nx2 - nx1), max(20, ny2 - ny1))
        else:
            if "l" in self._drag_mode:
                x1 = min(x2 - 20, max(0, x1 + dx))
            if "r" in self._drag_mode:
                x2 = max(x1 + 20, min(self._vid_w, x2 + dx))
            if "t" in self._drag_mode:
                y1 = min(y2 - 20, max(0, y1 + dy))
            if "b" in self._drag_mode:
                y2 = max(y1 + 20, min(self._vid_h, y2 + dy))
            new_r = RectangleGeometry(x1, y1, x2 - x1, y2 - y1)

        self.set_crop_rect(new_r, emit_signal=True)
        ev.accept()

    def mouseReleaseEvent(self, ev: QtGui.QMouseEvent) -> None:
        if ev.button() == QtCore.Qt.MouseButton.LeftButton:
            self._drag_mode = ""
            self._update_cursor_for_mode(self._hit_test_mode(ev.position()))
            ev.accept()
            return
        super().mouseReleaseEvent(ev)

    def _redraw_overlay(self) -> None:
        if self._raw_frame is None:
            return
        vis = (self._raw_frame // 2).astype(np.uint8)
        r = self._crop_rect
        vis[r.y : r.y + r.h, r.x : r.x + r.w] = self._raw_frame[
            r.y : r.y + r.h, r.x : r.x + r.w
        ]
        thick = max(2, min(self._vid_w, self._vid_h) // 300)
        cv2.rectangle(vis, (r.x, r.y), (r.x + r.w, r.y + r.h), (0, 255, 0), thick)
        hs = max(6, thick * 3)
        cx = r.x + r.w // 2
        cy = r.y + r.h // 2
        for hx, hy in (
            (r.x, r.y),
            (cx, r.y),
            (r.x + r.w, r.y),
            (r.x, cy),
            (r.x + r.w, cy),
            (r.x, r.y + r.h),
            (cx, r.y + r.h),
            (r.x + r.w, r.y + r.h),
        ):
            cv2.rectangle(
                vis,
                (hx - hs, hy - hs),
                (hx + hs, hy + hs),
                (0, 255, 0),
                -1,
            )
        self.setPixmap(CVFrame(vis).to_pixmap())


class CropSelectionDialog(QtWidgets.QDialog):
    """Диалог выбора области кадрирования видео с интерактивной рамкой мыши и кэшем кадра в ОЗУ."""

    def __init__(
        self,
        video_path: Path,
        initial_rect: RectangleGeometry | None = None,
        timestamps_sec: np.ndarray | None = None,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Кадрирование видео (перетащите рамку или её края мышью)")
        self.resize(820, 600)
        self.video_ctx = VideoContext.open(video_path, timestamps_sec=timestamps_sec)
        vw = max(20, self.video_ctx.width)
        vh = max(20, self.video_ctx.height)

        default_rect = initial_rect or RectangleGeometry(
            max(0, (vw - vh) // 2), 0, min(vw, vh), vh
        ).safe_bound(vw, vh)

        layout = QtWidgets.QVBoxLayout(self)
        self.preview_lbl = InteractiveCropLabel(vw, vh, default_rect, self)
        layout.addWidget(self.preview_lbl, 1)

        self._seek_timer = QtCore.QTimer(self)
        self._seek_timer.setSingleShot(True)
        self._seek_timer.setInterval(80)
        self._seek_timer.timeout.connect(self._load_slider_frame)

        self.slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.slider.setRange(0, max(0, self.video_ctx.total_frames - 1))
        self.slider.valueChanged.connect(lambda _v: self._seek_timer.start())
        layout.addWidget(self.slider)

        spin_row = QtWidgets.QHBoxLayout()
        self.sb_x = QtWidgets.QSpinBox()
        self.sb_y = QtWidgets.QSpinBox()
        self.sb_w = QtWidgets.QSpinBox()
        self.sb_h = QtWidgets.QSpinBox()
        for sb, max_v, init_v, min_v in (
            (self.sb_x, vw - 10, default_rect.x, 0),
            (self.sb_y, vh - 10, default_rect.y, 0),
            (self.sb_w, vw, default_rect.w, 10),
            (self.sb_h, vh, default_rect.h, 10),
        ):
            sb.setRange(min_v, max(min_v, max_v))
            sb.setValue(init_v)
            sb.valueChanged.connect(self._on_spinboxes_edited)

        self.preview_lbl.crop_changed.connect(self._on_mouse_crop_changed)

        for lbl_txt, sb in (
            ("X:", self.sb_x),
            ("Y:", self.sb_y),
            ("Ширина W:", self.sb_w),
            ("Высота H:", self.sb_h),
        ):
            spin_row.addWidget(QtWidgets.QLabel(lbl_txt))
            spin_row.addWidget(sb)
        layout.addLayout(spin_row)

        self.setWindowFlag(QtCore.Qt.WindowType.WindowCloseButtonHint, False)
        btns = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        configure_dialog_buttons(btns, "Применить", "Отмена")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)
        self._load_slider_frame()

    def get_crop_rect(self) -> RectangleGeometry:
        return self.preview_lbl.crop_rect

    def _on_mouse_crop_changed(self, rect: RectangleGeometry) -> None:
        for sb, val in (
            (self.sb_x, rect.x),
            (self.sb_y, rect.y),
            (self.sb_w, rect.w),
            (self.sb_h, rect.h),
        ):
            sb.blockSignals(True)
            sb.setValue(val)
            sb.blockSignals(False)

    def _on_spinboxes_edited(self) -> None:
        rect = RectangleGeometry(
            int(self.sb_x.value()),
            int(self.sb_y.value()),
            int(self.sb_w.value()),
            int(self.sb_h.value()),
        ).safe_bound(self.video_ctx.width, self.video_ctx.height)
        self.preview_lbl.set_crop_rect(rect, emit_signal=False)

    def _load_slider_frame(self) -> None:
        raw = self.video_ctx.read_frame(int(self.slider.value()))
        if raw is not None:
            self.preview_lbl.set_raw_frame(raw)

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        self._seek_timer.stop()
        self.video_ctx.close()
        super().closeEvent(event)


class OverlaySettingsDialog(QtWidgets.QDialog):
    """Окно настройки элементов видео-оверлея и параметров кодирования FFmpeg."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Настройки видео-оверлея и кодирования")
        self.setWindowFlag(QtCore.Qt.WindowType.WindowCloseButtonHint, False)
        self.resize(420, 560)
        layout = QtWidgets.QVBoxLayout(self)

        gb_text = QtWidgets.QGroupBox("Отображаемые поля телеметрии")
        lt_text = QtWidgets.QVBoxLayout(gb_text)
        self.cb_time = QtWidgets.QCheckBox("Время t (ММ:СС.с)")
        self.cb_time.setChecked(overlay_config.text.show_time)
        self.cb_emf = QtWidgets.QCheckBox("ЭДС термопары (мВ)")
        self.cb_emf.setChecked(overlay_config.text.show_emf)
        self.cb_temp = QtWidgets.QCheckBox("Температура T (°C)")
        self.cb_temp.setChecked(overlay_config.text.show_temp)
        self.cb_speed = QtWidgets.QCheckBox("Скорость нагрева dT/dt (°C/с)")
        self.cb_speed.setChecked(overlay_config.text.show_speed)
        self.cb_op = QtWidgets.QCheckBox("Имя оператора")
        self.cb_op.setChecked(overlay_config.text.show_operator)
        self.cb_smp = QtWidgets.QCheckBox("Название образца")
        self.cb_smp.setChecked(overlay_config.text.show_sample)
        self.cb_graph = QtWidgets.QCheckBox("Скользящий график скорости dT/dt")
        self.cb_graph.setChecked(overlay_config.graph.enabled)
        self.cb_add = QtWidgets.QCheckBox("Дополнительный текст:")
        self.cb_add.setChecked(overlay_config.additional_text_enabled)
        self.le_add = QtWidgets.QLineEdit(overlay_config.additional_text)

        for w in (
            self.cb_time,
            self.cb_emf,
            self.cb_temp,
            self.cb_speed,
            self.cb_op,
            self.cb_smp,
            self.cb_graph,
            self.cb_add,
            self.le_add,
        ):
            lt_text.addWidget(w)
        layout.addWidget(gb_text)

        gb_style = QtWidgets.QGroupBox("Размер шрифта и окно графика")
        form_style = QtWidgets.QFormLayout(gb_style)
        self.sb_main_size = QtWidgets.QSpinBox()
        self.sb_main_size.setRange(10, 96)
        self.sb_main_size.setSuffix(" px")
        self.sb_main_size.setValue(overlay_config.text.main_size)
        self.sb_add_size = QtWidgets.QSpinBox()
        self.sb_add_size.setRange(8, 72)
        self.sb_add_size.setSuffix(" px")
        self.sb_add_size.setValue(overlay_config.text.additional_size)
        self.sb_time_window = QtWidgets.QDoubleSpinBox()
        self.sb_time_window.setRange(5.0, 600.0)
        self.sb_time_window.setDecimals(1)
        self.sb_time_window.setSuffix(" с")
        self.sb_time_window.setValue(overlay_config.graph.time_window)
        form_style.addRow("Основной шрифт:", self.sb_main_size)
        form_style.addRow("Дополнительный шрифт:", self.sb_add_size)
        form_style.addRow("Окно графика dT/dt:", self.sb_time_window)
        layout.addWidget(gb_style)

        gb_enc = QtWidgets.QGroupBox("Кодирование видео (FFmpeg)")
        form_enc = QtWidgets.QFormLayout(gb_enc)
        self.cb_codec = QtWidgets.QComboBox()
        for label, codec_id in get_available_codecs():
            self.cb_codec.addItem(label, codec_id)
        idx_c = self.cb_codec.findData(overlay_config.video_encoding.codec)
        if idx_c >= 0:
            self.cb_codec.setCurrentIndex(idx_c)

        self.sb_crf = QtWidgets.QSpinBox()
        self.sb_crf.setRange(0, 28)
        self.sb_crf.setValue(overlay_config.video_encoding.crf)

        self.cb_preset = QtWidgets.QComboBox()
        self.cb_preset.addItems(["fast", "medium", "slow"])
        self.cb_preset.setCurrentText(overlay_config.video_encoding.preset)

        self.sb_threads = QtWidgets.QSpinBox()
        self.sb_threads.setRange(1, max(4, (os.cpu_count() or 4) * 2))
        self.sb_threads.setValue(overlay_config.video_encoding.render_threads)

        form_enc.addRow("Кодек:", self.cb_codec)
        form_enc.addRow("Качество CRF (0..28):", self.sb_crf)
        form_enc.addRow("Пресет скорости:", self.cb_preset)
        form_enc.addRow("Потоков рендеринга:", self.sb_threads)
        layout.addWidget(gb_enc)

        btns = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        configure_dialog_buttons(btns, "Сохранить", "Отмена")
        btns.accepted.connect(self._save)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _save(self) -> None:
        overlay_config.text.show_time = self.cb_time.isChecked()
        overlay_config.text.show_emf = self.cb_emf.isChecked()
        overlay_config.text.show_temp = self.cb_temp.isChecked()
        overlay_config.text.show_speed = self.cb_speed.isChecked()
        overlay_config.text.show_operator = self.cb_op.isChecked()
        overlay_config.text.show_sample = self.cb_smp.isChecked()
        overlay_config.text.main_size = int(self.sb_main_size.value())
        overlay_config.text.additional_size = int(self.sb_add_size.value())
        overlay_config.graph.enabled = self.cb_graph.isChecked()
        overlay_config.graph.time_window = float(self.sb_time_window.value())
        overlay_config.additional_text_enabled = self.cb_add.isChecked()
        overlay_config.additional_text = self.le_add.text().strip()
        overlay_config.video_encoding.codec = str(
            self.cb_codec.currentData() or "libx264"
        )
        overlay_config.video_encoding.crf = int(self.sb_crf.value())
        overlay_config.video_encoding.preset = self.cb_preset.currentText()
        overlay_config.video_encoding.render_threads = int(self.sb_threads.value())
        overlay_config.save()
        self.accept()
