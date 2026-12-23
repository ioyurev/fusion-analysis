from __future__ import annotations

import time
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from loguru import logger as log
from PySide6 import QtWidgets

from fusion_analysis.calibration_dialog import TemperatureTractDialog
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
    OverlapStatus,
    ProcessProgress,
    ProcessResult,
    RectangleGeometry,
    load_video_measurement,
    overlay_config,
)

if TYPE_CHECKING:
    from fusion_analysis.video_overlay.tab import VideoOverlayTab


def pick_data_file(tab: VideoOverlayTab) -> None:
    fname, _ = QtWidgets.QFileDialog.getOpenFileName(  # noqa: PU001
        tab,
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
        tab._apply_loaded_measurement(loaded)  # noqa: SLF001
    except Exception as exc:  # noqa: BLE001
        log.opt(exception=True).bind(path=fname, error=repr(exc)).error(
            "Failed to load measurement file in Video Overlay tab"
        )
        QtWidgets.QMessageBox.critical(
            tab,
            "Ошибка чтения данных",
            f"Не удалось загрузить файл: {exc}",
        )


def pick_video_file(tab: VideoOverlayTab) -> None:
    for bin_name in ("ffmpeg", "ffprobe"):
        try:
            resolve_ffmpeg_binary(bin_name)
        except FileNotFoundError as exc:
            QtWidgets.QMessageBox.critical(tab, "FFmpeg не найден", str(exc))
            return

    fname, _ = QtWidgets.QFileDialog.getOpenFileName(  # noqa: PU001
        tab,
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
        tab._stop_playback()  # noqa: SLF001
        w, h = FFmpeg().get_resolution(v_path)  # noqa: PU001
        tab.pipeline.video_path_input = v_path
        tab.pipeline.crop_rect = None
        tab.btn_crop.setEnabled(True)
        tab.btn_reset_crop.setEnabled(False)
        tab.edit_video.setText(str(v_path))
        vinfo = build_video_info(v_path, crop_rect=None)
        tab.session.video_info = vinfo
        log.bind(
            path=str(vinfo.path),
            input_width=vinfo.input_width,
            input_height=vinfo.input_height,
            fps_nominal=round(vinfo.fps_nominal, 3),
            real_fps=(round(vinfo.real_fps, 3) if vinfo.real_fps is not None else None),
            total_frames=vinfo.total_frames,
            duration_sec=round(vinfo.duration_sec, 3),
            codec_name=vinfo.codec_name,
            pix_fmt=vinfo.pix_fmt,
            timestamps_available=vinfo.timestamps_available,
            first_timestamp_sec=vinfo.first_timestamp_sec,
            last_timestamp_sec=vinfo.last_timestamp_sec,
        ).info("Loaded video stream in Video Overlay tab")
        tab.video_preview.clear_export_pixmap()
        tab.video_preview.set_video_geometry(w, h, crop_rect=None)
        tab._refresh_timeline_and_aligned()  # noqa: SLF001
        tab._refresh_info_panel()  # noqa: SLF001
        tab._load_media_player_source(v_path)  # noqa: SLF001
    except Exception as exc:  # noqa: BLE001
        log.opt(exception=True).bind(path=str(v_path), error=repr(exc)).error(
            "Failed to open video file in Video Overlay tab"
        )
        QtWidgets.QMessageBox.critical(
            tab,
            "Ошибка видеофайла",
            f"Не удалось открыть видео: {exc}",
        )


def cancel_export(tab: VideoOverlayTab) -> None:
    if tab.pipeline.isRunning():
        tab.btn_cancel_export.setEnabled(False)
        tab.lbl_eta.setText("Отмена экспорта...")
        tab.pipeline.stop()


def open_crop_dialog(tab: VideoOverlayTab) -> None:
    if tab.pipeline.video_path_input is None:
        return
    tab._stop_playback()  # noqa: SLF001
    ts_arr = (
        tab.session.video_info.timestamps_sec
        if tab.session.video_info is not None
        else None
    )
    dlg = CropSelectionDialog(
        tab.pipeline.video_path_input,
        initial_rect=tab.pipeline.crop_rect,
        timestamps_sec=ts_arr,
        parent=tab,
    )
    if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
        apply_crop(tab, dlg.get_crop_rect())


def apply_crop(tab: VideoOverlayTab, rect: RectangleGeometry) -> None:
    tab.pipeline.crop_rect = rect
    if tab.session.video_info is not None:
        tab.session.video_info = replace(tab.session.video_info, crop_rect=rect)
        tab._refresh_info_panel()  # noqa: SLF001
    tab.video_preview.set_video_geometry(
        tab.session.video_info.input_width if tab.session.video_info else 1920,
        tab.session.video_info.input_height if tab.session.video_info else 1080,
        crop_rect=rect,
    )
    tab.btn_reset_crop.setEnabled(True)
    if tab.slider.isEnabled():
        tab.media_player.setPosition(
            tab._frame_index_to_ms(tab.slider.value())  # noqa: SLF001
        )


def reset_crop(tab: VideoOverlayTab) -> None:
    tab.pipeline.crop_rect = None
    if tab.session.video_info is not None:
        tab.session.video_info = replace(tab.session.video_info, crop_rect=None)
        tab.video_preview.set_video_geometry(
            tab.session.video_info.input_width,
            tab.session.video_info.input_height,
            crop_rect=None,
        )
        tab._refresh_info_panel()  # noqa: SLF001
    tab.btn_reset_crop.setEnabled(False)
    if tab.slider.isEnabled():
        tab.media_player.setPosition(
            tab._frame_index_to_ms(tab.slider.value())  # noqa: SLF001
        )


def open_overlay_settings(tab: VideoOverlayTab) -> None:
    OverlaySettingsDialog(parent=tab).exec()


def set_controls_enabled(tab: VideoOverlayTab, enabled: bool) -> None:
    for w in (
        tab.btn_data,
        tab.btn_video,
        tab.btn_crop,
        tab.btn_settings,
        tab.cb_excel,
        tab.slider,
        tab.btn_play,
        tab.btn_prev_frame,
        tab.btn_next_frame,
    ):
        w.setEnabled(enabled)
    tab.btn_reset_crop.setEnabled(enabled and tab.pipeline.crop_rect is not None)
    tl = tab.pipeline.timeline
    tab.btn_export.setEnabled(
        enabled and tl is not None and tl.status is not OverlapStatus.NONE
    )
    tab.btn_cancel_export.setEnabled(not enabled)


def start_export(tab: VideoOverlayTab) -> None:
    tab._stop_playback()  # noqa: SLF001
    if tab.pipeline.data is None or tab.pipeline.timeline is None:
        return
    fname, _ = QtWidgets.QFileDialog.getSaveFileName(  # noqa: PU001
        tab,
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

    set_controls_enabled(tab, False)
    tab.render_start_time = time.perf_counter()
    tab.current_render_fps = 0.0
    tab.pipeline.video_path_output = out_path
    if tab.cb_excel.isChecked():
        try:
            tab.pipeline.data.to_excel(out_path.with_suffix(".xlsx"))
        except Exception as exc:  # noqa: BLE001
            log.bind(error=str(exc)).warning("Excel export failed")
    tab.pipeline.start()


def on_stage_finished(tab: VideoOverlayTab, tpl: tuple[int, str, str]) -> None:
    total, _, _ = tpl
    tab.progressbar.setValue(0)
    tab.progressbar.setMaximum(max(1, int(total)))


def on_fps_updated(tab: VideoOverlayTab, fps: float) -> None:
    tab.current_render_fps = fps
    update_eta_label(tab)


def on_stage_progress(tab: VideoOverlayTab, progress: ProcessProgress) -> None:
    tab.progressbar.setValue(progress.value)
    update_eta_label(tab)
    if progress.frame is not None:
        tab.video_preview.show_export_pixmap(progress.frame.to_pixmap())


def update_eta_label(tab: VideoOverlayTab) -> None:
    if tab.render_start_time is None:
        return
    elapsed = time.perf_counter() - tab.render_start_time
    el_s = f"{int(elapsed // 60):02d}:{int(elapsed % 60):02d}"
    rem = max(0, tab.progressbar.maximum() - tab.progressbar.value())
    eta_s = (
        f"{int((rem / tab.current_render_fps) // 60):02d}:{int((rem / tab.current_render_fps) % 60):02d}"
        if tab.current_render_fps > 0 and rem > 0
        else "--:--"
    )
    tab.lbl_eta.setText(
        f"FPS: {tab.current_render_fps:.1f} | Прошло: {el_s} | Осталось: {eta_s}"
    )


def on_work_finished(tab: VideoOverlayTab, res: ProcessResult) -> None:
    tab.render_start_time = None
    TempDirManager.cleanup()
    set_controls_enabled(tab, True)
    tab.progressbar.setValue(0)
    tab.video_preview.clear_export_pixmap()
    was_cancelled = (
        tab.pipeline.cv_agent is not None and tab.pipeline.cv_agent.is_interrupted
    )
    if res.is_success and was_cancelled:
        tab.lbl_eta.setText("Экспорт видео отменён")
        QtWidgets.QMessageBox.information(
            tab, "Экспорт отменён", "Экспорт видео был отменён."
        )
    elif res.is_success:
        tab.lbl_eta.setText("Экспорт видео успешно завершён")
        QtWidgets.QMessageBox.information(
            tab, "Готово", "Обработка и экспорт видео завершены."
        )
    else:
        tab.lbl_eta.setText("Ошибка при обработке видео")
        detail = res.error_message or "Подробности записаны в журнал работы (F12)."
        box = QtWidgets.QMessageBox(tab)
        box.setIcon(QtWidgets.QMessageBox.Icon.Critical)
        box.setWindowTitle("Ошибка экспорта")
        box.setText(f"Не удалось завершить экспорт видео:\n{detail}")
        if res.traceback_msg:
            box.setDetailedText(res.traceback_msg)
        box.exec()


def open_tract_dialog(tab: VideoOverlayTab) -> None:
    tract = (
        tab.session.measurement.info.tract_summary
        if tab.session.measurement is not None
        else None
    )
    if tract is None:
        return
    if tab.tract_dialog is None:
        tab.tract_dialog = TemperatureTractDialog(tract, parent=tab)
    else:
        tab.tract_dialog.set_summary(tract)
    tab.tract_dialog.show()
    tab.tract_dialog.raise_()
    tab.tract_dialog.activateWindow()
