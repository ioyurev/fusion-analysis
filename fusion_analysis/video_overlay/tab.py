from __future__ import annotations

import time
from dataclasses import asdict, replace
from pathlib import Path

import numpy as np
from fusion_common import MeasurementRecord, resolve_ui_icon
from loguru import logger as log
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtMultimedia import QMediaPlayer

from fusion_analysis.calibration_dialog import TemperatureTractDialog
from fusion_analysis.calibration_info import is_temp_outside_calibration
from fusion_analysis.importers import ALL_SUPPORTED_FILTER
from fusion_analysis.video_overlay.dialogs import (
    CropSelectionDialog,
    OverlaySettingsDialog,
)
from fusion_analysis.video_overlay.ffmpeg_pipe import (
    FFmpeg,
    TempDirManager,
    build_video_info,
    resolve_ffmpeg_binary,
)
from fusion_analysis.video_overlay.models import (
    LoadedVideoMeasurement,
    OverlapStatus,
    OverlaySessionState,
    ProcessProgress,
    ProcessResult,
    RectangleGeometry,
    load_video_measurement,
    overlay_config,
    record_to_video_measurement,
)
from fusion_analysis.video_overlay.renderer import VideoExportPipeline
from fusion_analysis.video_overlay.tab_ui import VideoOverlayTabUi
from fusion_analysis.video_overlay.timeline import (
    AlignedData,
    build_aligned_info,
    build_timeline_selection,
    update_video_info_with_timeline,
)

QtCore.QLoggingCategory.setFilterRules("qt.multimedia.ffmpeg*=false")


class VideoOverlayTab(VideoOverlayTabUi):
    """Нативный видеоплеер термомикроскопии ВТА на QMediaPlayer с синхронным графиком и экспортом MP4."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = OverlaySessionState()
        self.aligned_data: AlignedData | None = None
        self.pipeline = VideoExportPipeline(self)
        self.current_fps: float = 25.0
        self.preview_total_frames: int = 0
        self.render_start_time: float | None = None
        self.current_render_fps: float = 0.0
        self._seek_on_load_pending: bool = False
        self.tract_dialog: TemperatureTractDialog | None = None

        self.media_player = QMediaPlayer(self)
        self.build_ui()
        self.btn_data.clicked.connect(self._pick_data_file)
        self.btn_video.clicked.connect(self._pick_video_file)
        self.btn_crop.clicked.connect(self._open_crop_dialog)
        self.btn_reset_crop.clicked.connect(self._reset_crop)
        self.btn_settings.clicked.connect(self._open_overlay_settings)
        self.btn_export.clicked.connect(self._start_export)
        self.btn_cancel_export.clicked.connect(self._cancel_export)
        self.btn_prev_frame.clicked.connect(lambda: self._step_frame(-1))
        self.btn_next_frame.clicked.connect(lambda: self._step_frame(1))
        self.btn_play.clicked.connect(self._toggle_playback)
        self.cb_play_speed.currentIndexChanged.connect(self._on_play_speed_changed)
        self.slider.valueChanged.connect(self._on_slider_changed)
        ctx = QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut
        self._sc_space = QtGui.QShortcut(QtGui.QKeySequence("Space"), self, context=ctx)
        self._sc_space.activated.connect(self._shortcut_toggle_play)
        self._sc_left = QtGui.QShortcut(QtGui.QKeySequence("Left"), self, context=ctx)
        self._sc_left.activated.connect(lambda: self._shortcut_step(-1))
        self._sc_right = QtGui.QShortcut(QtGui.QKeySequence("Right"), self, context=ctx)
        self._sc_right.activated.connect(lambda: self._shortcut_step(1))
        self.media_player.setVideoOutput(self.video_preview.video_item)
        self.media_player.playbackStateChanged.connect(self._on_playback_state_changed)
        self.media_player.mediaStatusChanged.connect(self._on_media_status_changed)
        self.media_player.positionChanged.connect(self._on_media_position_changed)
        self.media_player.errorOccurred.connect(self._on_media_error)

        self.pipeline.stage_progress.connect(self._on_stage_progress)
        self.pipeline.stage_finished.connect(self._on_stage_finished)
        self.pipeline.fps_updated.connect(self._on_fps_updated)
        self.pipeline.work_finished.connect(self._on_work_finished)
        self.session_info.tract_details_requested.connect(self._open_tract_dialog)

    def _is_input_focused(self) -> bool:
        return isinstance(
            self.focusWidget(),
            (
                QtWidgets.QLineEdit,
                QtWidgets.QAbstractSpinBox,
                QtWidgets.QComboBox,
            ),
        )

    def _shortcut_toggle_play(self) -> None:
        if self.btn_play.isEnabled() and not self._is_input_focused():
            self._toggle_playback()

    def _shortcut_step(self, delta: int) -> None:
        if self.slider.isEnabled() and not self._is_input_focused():
            self._step_frame(delta)

    def _cancel_export(self) -> None:
        if self.pipeline.isRunning():
            self.btn_cancel_export.setEnabled(False)
            self.lbl_eta.setText("Отмена экспорта...")
            self.pipeline.stop()

    def set_loaded_record(self, record: MeasurementRecord) -> None:
        loaded = record_to_video_measurement(record)
        self._apply_loaded_measurement(loaded)

    def _apply_loaded_measurement(self, loaded: LoadedVideoMeasurement) -> None:
        self.session.measurement = loaded
        self.pipeline.data = loaded.data
        self.edit_data.setText(str(loaded.data.path))
        info_dict = asdict(loaded.info)
        info_dict["path"] = str(loaded.info.path)
        log.bind(**info_dict).info("Loaded measurement data into Video Overlay tab")
        self._refresh_timeline_and_aligned()
        self._refresh_info_panel()
        self._update_telemetry_and_cursor(self.slider.value())

    def _pick_data_file(self) -> None:
        fname, _ = QtWidgets.QFileDialog.getOpenFileName(  # noqa: PU001
            self,
            "Открыть файл измерения для видео-оверлея",
            overlay_config.last_dirs.get("data", ""),
            ALL_SUPPORTED_FILTER,
        )
        if not fname:
            return
        try:
            data_path = Path(fname)
            overlay_config.last_dirs["data"] = str(data_path.parent)
            overlay_config.save()
            loaded = load_video_measurement(data_path)
            self._apply_loaded_measurement(loaded)
        except Exception as exc:  # noqa: BLE001
            log.opt(exception=True).bind(path=fname, error=repr(exc)).error(
                "Failed to load measurement file in Video Overlay tab"
            )
            QtWidgets.QMessageBox.critical(
                self,
                "Ошибка чтения данных",
                f"Не удалось загрузить файл: {exc}",
            )

    def _pick_video_file(self) -> None:
        for bin_name in ("ffmpeg", "ffprobe"):
            try:
                resolve_ffmpeg_binary(bin_name)
            except FileNotFoundError as exc:
                QtWidgets.QMessageBox.critical(
                    self,
                    "FFmpeg не найден",
                    str(exc),
                )
                return

        fname, _ = QtWidgets.QFileDialog.getOpenFileName(  # noqa: PU001
            self,
            "Выбрать видеофайл ВТА",
            overlay_config.last_dirs.get("video", ""),
            "Видео (*.asf *.mp4 *.avi *.mkv);;Все файлы (*.*)",
        )
        if not fname:
            return
        v_path = Path(fname)
        overlay_config.last_dirs["video"] = str(v_path.parent)
        overlay_config.save()
        try:
            self._stop_playback()
            w, h = FFmpeg().get_resolution(v_path)  # noqa: PU001
            self.pipeline.video_path_input = v_path
            self.pipeline.crop_rect = None
            self.btn_crop.setEnabled(True)
            self.btn_reset_crop.setEnabled(False)
            self.edit_video.setText(str(v_path))
            vinfo = build_video_info(v_path, crop_rect=None)
            self.session.video_info = vinfo
            log.bind(
                path=str(vinfo.path),
                input_width=vinfo.input_width,
                input_height=vinfo.input_height,
                fps_nominal=round(vinfo.fps_nominal, 3),
                real_fps=(
                    round(vinfo.real_fps, 3) if vinfo.real_fps is not None else None
                ),
                total_frames=vinfo.total_frames,
                duration_sec=round(vinfo.duration_sec, 3),
                codec_name=vinfo.codec_name,
                pix_fmt=vinfo.pix_fmt,
                timestamps_available=vinfo.timestamps_available,
                first_timestamp_sec=vinfo.first_timestamp_sec,
                last_timestamp_sec=vinfo.last_timestamp_sec,
            ).info("Loaded video stream in Video Overlay tab")
            self.video_preview.clear_export_pixmap()
            self.video_preview.set_video_geometry(w, h, crop_rect=None)
            self._refresh_timeline_and_aligned()
            self._refresh_info_panel()
            self._load_media_player_source(v_path)
        except Exception as exc:  # noqa: BLE001
            log.opt(exception=True).bind(path=str(v_path), error=repr(exc)).error(
                "Failed to open video file in Video Overlay tab"
            )
            QtWidgets.QMessageBox.critical(
                self,
                "Ошибка видеофайла",
                f"Не удалось открыть видео: {exc}",
            )

    def _load_media_player_source(self, video_path: Path) -> None:
        if self.session.video_info is not None:
            self.preview_total_frames = max(0, self.session.video_info.total_frames)
            self.current_fps = max(
                1.0,
                float(
                    self.session.video_info.real_fps
                    or self.session.video_info.fps_nominal
                ),
            )
        self._refresh_slider_range()
        self._seek_on_load_pending = True
        self.media_player.setSource(
            QtCore.QUrl.fromLocalFile(str(video_path.resolve()))
        )
        self.slider.blockSignals(True)
        self.slider.setValue(0)
        self.slider.blockSignals(False)
        self._update_telemetry_and_cursor(0)

    def _active_timestamps_sec(self) -> np.ndarray | None:
        tl = self.pipeline.timeline
        if (
            tl is not None
            and tl.status is not OverlapStatus.NONE
            and len(tl.kept_timestamps_sec) > 0
        ):
            return tl.kept_timestamps_sec
        if (
            self.session.video_info is not None
            and len(self.session.video_info.timestamps_sec) > 0
        ):
            return self.session.video_info.timestamps_sec
        return None

    def _video_first_ts_sec(self) -> float:
        if (
            self.session.video_info is not None
            and self.session.video_info.first_timestamp_sec is not None
        ):
            return float(self.session.video_info.first_timestamp_sec)
        return 0.0

    def _frame_index_to_ms(self, frame_index: int) -> int:
        ts = self._active_timestamps_sec()
        if ts is not None and len(ts) > 0:
            clamped = max(0, min(len(ts) - 1, int(frame_index)))
            rel_s = max(0.0, float(ts[clamped]) - self._video_first_ts_sec())
            return round(rel_s * 1000.0)
        return round((max(0, frame_index) / max(1.0, self.current_fps)) * 1000.0)

    def _ms_to_frame_index(self, pos_ms: int) -> int:
        ts = self._active_timestamps_sec()
        if ts is not None and len(ts) > 0:
            abs_s = self._video_first_ts_sec() + (max(0, pos_ms) / 1000.0)
            idx = int(np.searchsorted(ts, abs_s, side="left"))
            return max(0, min(len(ts) - 1, idx))
        max_i = max(0, self.slider.maximum())
        idx = round((max(0, pos_ms) / 1000.0) * self.current_fps)
        return max(0, min(max_i, idx))

    def _on_media_status_changed(self, status: QMediaPlayer.MediaStatus) -> None:
        if (
            status == QMediaPlayer.MediaStatus.LoadedMedia
            and self._seek_on_load_pending
        ):
            self._seek_on_load_pending = False
            self.media_player.pause()
            self.media_player.setPosition(self._frame_index_to_ms(0))
        elif status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.media_player.pause()

    def _on_playback_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        is_playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.btn_play.setIcon(
            resolve_ui_icon(
                QtGui.QIcon.ThemeIcon.MediaPlaybackPause
                if is_playing
                else QtGui.QIcon.ThemeIcon.MediaPlaybackStart,
                QtWidgets.QStyle.StandardPixmap.SP_MediaPause
                if is_playing
                else QtWidgets.QStyle.StandardPixmap.SP_MediaPlay,
            )
        )
        self.btn_play.setText("Пауза" if is_playing else "Пуск")

    def _on_media_position_changed(self, pos_ms: int) -> None:
        if not self.slider.isEnabled():
            return
        ts = self._active_timestamps_sec()
        if (
            ts is not None
            and len(ts) > 0
            and self.media_player.playbackState()
            == QMediaPlayer.PlaybackState.PlayingState
        ):
            max_ms = self._frame_index_to_ms(len(ts) - 1)
            if pos_ms >= max_ms:
                self.media_player.pause()
        idx = self._ms_to_frame_index(pos_ms)
        if not self.slider.isSliderDown():
            self.slider.blockSignals(True)
            self.slider.setValue(idx)
            self.slider.blockSignals(False)
        self._update_telemetry_and_cursor(idx)

    def _on_media_error(self, error: QMediaPlayer.Error, error_str: str) -> None:
        log.bind(error=str(error), message=error_str).error(
            "QMediaPlayer playback error"
        )
        msg = error_str or str(error)
        self.lbl_eta.setText(f"Ошибка воспроизведения видео: {msg}")

    def _on_slider_changed(self, val: int) -> None:
        self.video_preview.clear_export_pixmap()
        self._update_telemetry_and_cursor(val)
        if self.media_player.playbackState() == QMediaPlayer.PlaybackState.StoppedState:
            self.media_player.pause()
        self.media_player.setPosition(self._frame_index_to_ms(val))

    def _step_frame(self, delta: int) -> None:
        self._stop_playback()
        if not self.slider.isEnabled():
            return
        new_idx = max(0, min(self.slider.maximum(), self.slider.value() + delta))
        self.slider.setValue(new_idx)

    def _toggle_playback(self) -> None:
        self.video_preview.clear_export_pixmap()
        if self.media_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.media_player.pause()
        else:
            if self.slider.value() >= self.slider.maximum():
                self.slider.setValue(0)
            self._on_play_speed_changed()
            self.media_player.play()

    def _stop_playback(self) -> None:
        if self.media_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.media_player.pause()

    def _on_play_speed_changed(self) -> None:
        mult = float(self.cb_play_speed.currentData() or 1.0)
        self.media_player.setPlaybackRate(mult)

    def _update_telemetry_and_cursor(self, idx: int) -> None:
        self.sync_plot.set_cursor_index(idx)
        total = self.slider.maximum() + 1 if self.slider.isEnabled() else 0
        if self.aligned_data is not None and 0 <= idx < len(
            self.aligned_data.timestamps
        ):
            t_s = float(self.aligned_data.timestamps[idx])
            tel = self.aligned_data.at_index(idx)
            mins, secs = divmod(max(0.0, t_s), 60.0)  # noqa: PU001
            t_str = f"{mins:02.0f}:{secs:04.1f} ({t_s / 60.0:.2f} мин)"
            tract = (
                self.session.measurement.info.tract_summary
                if self.session.measurement is not None
                else None
            )
            outside_tag = (
                " (вне реп.)" if is_temp_outside_calibration(tract, tel.temp) else ""
            )
            temp_str = (
                f"{tel.temp:.1f} °C{outside_tag}" if tel.temp is not None else "— °C"
            )
            emf_str = f"{tel.emf:.3f} мВ"
            spd_str = f"{tel.speed:.2f} °C/с" if tel.speed is not None else "— °C/с"
            self.lbl_telemetry.setText(
                f"Кадр: {idx + 1}/{total} | t: {t_str} | T: {temp_str} | E: {emf_str} | dT/dt: {spd_str}"
            )
        else:
            t_s = idx / max(1.0, self.current_fps)
            self.lbl_telemetry.setText(
                f"Кадр: {idx + 1}/{total} | t: {t_s / 60.0:.2f} мин | T: — °C | E: — мВ | dT/dt: — °C/с"
            )

    def _refresh_slider_range(self) -> None:
        tl = self.pipeline.timeline
        if tl is not None and tl.status is not OverlapStatus.NONE:
            max_i = max(0, tl.kept_frames - 1)
            enabled = tl.kept_frames > 0
        elif self.preview_total_frames > 0:
            max_i = max(0, self.preview_total_frames - 1)
            enabled = True
        else:
            max_i = 0
            enabled = False
        self.slider.setRange(0, max_i)
        for w in (
            self.slider,
            self.btn_play,
            self.btn_prev_frame,
            self.btn_next_frame,
        ):
            w.setEnabled(enabled)

    def _refresh_timeline_and_aligned(self) -> None:
        if self.session.measurement is not None and self.session.video_info is None:
            d = self.session.measurement.data
            self.aligned_data = AlignedData(
                timestamps=d.time,
                emf=d.emf,
                temp=d.temp,
                speed=d.speed,
            )
            self.sync_plot.set_aligned_data(self.aligned_data)
            self.session.timeline = None
            self.session.aligned_info = None
            self.btn_export.setEnabled(False)
            return

        if self.session.measurement is None or self.session.video_info is None:
            self.aligned_data = None
            self.sync_plot.set_aligned_data(None)
            self.session.timeline = None
            self.session.aligned_info = None
            self.btn_export.setEnabled(False)
            return

        tl = build_timeline_selection(
            data=self.session.measurement.data,
            video_info=self.session.video_info,
        )
        self.session.timeline = tl
        self.session.video_info = update_video_info_with_timeline(
            self.session.video_info, tl
        )
        self.session.aligned_info = build_aligned_info(
            self.session.measurement.data, self.session.video_info, tl
        )
        self.pipeline.timeline = tl
        if tl.status is not OverlapStatus.NONE and len(tl.kept_timestamps_sec) > 0:
            self.aligned_data = AlignedData.from_data(
                tl.kept_timestamps_sec, self.session.measurement.data
            )
        else:
            self.aligned_data = AlignedData(
                timestamps=np.array([], dtype=float),
                emf=np.array([], dtype=float),
                temp=None,
                speed=None,
            )
        self.sync_plot.set_aligned_data(self.aligned_data)
        self.btn_export.setEnabled(tl.status is not OverlapStatus.NONE)
        self._refresh_slider_range()

    def _refresh_info_panel(self) -> None:
        self.session_info.set_measurement_info(
            self.session.measurement.info if self.session.measurement else None
        )
        self.session_info.set_video_info(self.session.video_info)
        self.session_info.set_aligned_info(self.session.aligned_info)

    def _open_crop_dialog(self) -> None:
        if self.pipeline.video_path_input is None:
            return
        self._stop_playback()
        ts_arr = (
            self.session.video_info.timestamps_sec
            if self.session.video_info is not None
            else None
        )
        dlg = CropSelectionDialog(
            self.pipeline.video_path_input,
            initial_rect=self.pipeline.crop_rect,
            timestamps_sec=ts_arr,
            parent=self,
        )
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self._apply_crop(dlg.get_crop_rect())

    def _apply_crop(self, rect: RectangleGeometry) -> None:
        self.pipeline.crop_rect = rect
        if self.session.video_info is not None:
            self.session.video_info = replace(self.session.video_info, crop_rect=rect)
            self._refresh_info_panel()
        self.video_preview.set_video_geometry(
            self.session.video_info.input_width if self.session.video_info else 1920,
            self.session.video_info.input_height if self.session.video_info else 1080,
            crop_rect=rect,
        )
        self.btn_reset_crop.setEnabled(True)
        if self.slider.isEnabled():
            self.media_player.setPosition(self._frame_index_to_ms(self.slider.value()))

    def _reset_crop(self) -> None:
        self.pipeline.crop_rect = None
        if self.session.video_info is not None:
            self.session.video_info = replace(self.session.video_info, crop_rect=None)
            self.video_preview.set_video_geometry(
                self.session.video_info.input_width,
                self.session.video_info.input_height,
                crop_rect=None,
            )
            self._refresh_info_panel()
        self.btn_reset_crop.setEnabled(False)
        if self.slider.isEnabled():
            self.media_player.setPosition(self._frame_index_to_ms(self.slider.value()))

    def _open_overlay_settings(self) -> None:
        OverlaySettingsDialog(parent=self).exec()

    def _set_controls_enabled(self, enabled: bool) -> None:
        for w in (
            self.btn_data,
            self.btn_video,
            self.btn_crop,
            self.btn_settings,
            self.cb_excel,
            self.slider,
            self.btn_play,
            self.btn_prev_frame,
            self.btn_next_frame,
        ):
            w.setEnabled(enabled)
        self.btn_reset_crop.setEnabled(enabled and self.pipeline.crop_rect is not None)
        tl = self.pipeline.timeline
        self.btn_export.setEnabled(
            enabled and tl is not None and tl.status is not OverlapStatus.NONE
        )
        self.btn_cancel_export.setEnabled(not enabled)

    def _start_export(self) -> None:
        self._stop_playback()
        if self.pipeline.data is None or self.pipeline.timeline is None:
            return
        fname, _ = QtWidgets.QFileDialog.getSaveFileName(  # noqa: PU001
            self,
            "Сохранить видео с оверлеем",
            overlay_config.last_dirs.get("export_mp4", ""),
            "Видео MP4 (*.mp4)",
        )
        if not fname:
            return
        out_path = Path(fname)
        if out_path.suffix.lower() != ".mp4":
            out_path = out_path.with_suffix(".mp4")
        overlay_config.last_dirs["export_mp4"] = str(out_path.parent)
        overlay_config.save()

        self._set_controls_enabled(False)
        self.render_start_time = time.perf_counter()
        self.current_render_fps = 0.0
        self.pipeline.video_path_output = out_path
        if self.cb_excel.isChecked():
            try:
                self.pipeline.data.to_excel(out_path.with_suffix(".xlsx"))
            except Exception as exc:  # noqa: BLE001
                log.bind(error=str(exc)).warning("Excel export failed")
        self.pipeline.start()

    def _on_stage_finished(self, tpl: tuple[int, str, str]) -> None:
        total, _, _ = tpl
        self.progressbar.setValue(0)
        self.progressbar.setMaximum(max(1, int(total)))

    def _on_fps_updated(self, fps: float) -> None:
        self.current_render_fps = fps
        self._update_eta_label()

    def _on_stage_progress(self, progress: ProcessProgress) -> None:
        self.progressbar.setValue(progress.value)
        self._update_eta_label()
        if progress.frame is not None:
            self.video_preview.show_export_pixmap(progress.frame.to_pixmap())

    def _update_eta_label(self) -> None:
        if self.render_start_time is None:
            return
        elapsed = time.perf_counter() - self.render_start_time
        el_s = f"{int(elapsed // 60):02d}:{int(elapsed % 60):02d}"
        rem = max(0, self.progressbar.maximum() - self.progressbar.value())
        eta_s = (
            f"{int((rem / self.current_render_fps) // 60):02d}:{int((rem / self.current_render_fps) % 60):02d}"
            if self.current_render_fps > 0 and rem > 0
            else "--:--"
        )
        self.lbl_eta.setText(
            f"FPS: {self.current_render_fps:.1f} | Прошло: {el_s} | Осталось: {eta_s}"
        )

    def _on_work_finished(self, res: ProcessResult) -> None:
        self.render_start_time = None
        TempDirManager.cleanup()
        self._set_controls_enabled(True)
        self.progressbar.setValue(0)
        self.video_preview.clear_export_pixmap()
        was_cancelled = (
            self.pipeline.cv_agent is not None and self.pipeline.cv_agent.is_interrupted
        )
        if res.is_success and was_cancelled:
            self.lbl_eta.setText("Экспорт видео отменён")
            QtWidgets.QMessageBox.information(
                self, "Экспорт отменён", "Экспорт видео был отменён."
            )
        elif res.is_success:
            self.lbl_eta.setText("Экспорт видео успешно завершён")
            QtWidgets.QMessageBox.information(
                self, "Готово", "Обработка и экспорт видео завершены."
            )
        else:
            self.lbl_eta.setText("Ошибка при обработке видео")
            detail = res.error_message or "Подробности записаны в журнал работы (F12)."
            box = QtWidgets.QMessageBox(self)
            box.setIcon(QtWidgets.QMessageBox.Icon.Critical)
            box.setWindowTitle("Ошибка экспорта")
            box.setText(f"Не удалось завершить экспорт видео:\n{detail}")
            if res.traceback_msg:
                box.setDetailedText(res.traceback_msg)
            box.exec()

    def _open_tract_dialog(self) -> None:
        tract = (
            self.session.measurement.info.tract_summary
            if self.session.measurement is not None
            else None
        )
        if tract is None:
            return
        if self.tract_dialog is None:
            self.tract_dialog = TemperatureTractDialog(tract, parent=self)
        else:
            self.tract_dialog.set_summary(tract)
        self.tract_dialog.show()
        self.tract_dialog.raise_()
        self.tract_dialog.activateWindow()

    def shutdown(self) -> None:
        if self.tract_dialog is not None:
            self.tract_dialog.close()
        self._stop_playback()
        self.media_player.setSource(QtCore.QUrl())
        if self.pipeline.isRunning():
            self.pipeline.stop()
            self.pipeline.wait(5000)
        TempDirManager.cleanup()
