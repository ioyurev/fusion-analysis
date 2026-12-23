from __future__ import annotations

import contextlib
import subprocess
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
from loguru import logger as log
from PySide6 import QtCore

from fusion_analysis.video_overlay.ffmpeg_pipe import (
    TempDirManager,
    VideoContext,
    build_codec_args,
    resolve_ffmpeg_binary,
)
from fusion_analysis.video_overlay.frame_drawing import (
    CVFrame,
    GraphOverlay,
    make_frame,
)
from fusion_analysis.video_overlay.models import (
    OverlapStatus,
    ProcessProgress,
    ProcessResult,
    RectangleGeometry,
    TimelineSelection,
    VideoMeasurementData,
    ensure_even,
    get_graph_size,
    overlay_config,
)
from fusion_analysis.video_overlay.timeline import (
    AlignedData,
    build_vfr_setpts_script_content,
)

if TYPE_CHECKING:
    from pathlib import Path


class FrameRenderer:
    """Единый рендерер кадров для интерактивного превью и пакетного экспорта."""

    def __init__(
        self,
        video_ctx: VideoContext,
        data: VideoMeasurementData,
        timestamps: np.ndarray | None = None,
        crop_rect: RectangleGeometry | None = None,
        graph_enabled: bool = True,
    ) -> None:
        self.video_ctx = video_ctx
        self.data = data
        self.crop_rect = crop_rect

        if timestamps is None:
            duration = video_ctx.total_frames / max(1.0, video_ctx.fps)
            timestamps = np.linspace(0.0, duration, max(1, video_ctx.total_frames))

        self.aligned = AlignedData.from_data(timestamps, data)
        self.graph_renderer: GraphOverlay | None = None
        if graph_enabled and self.aligned.speed is not None:
            fw = crop_rect.w if crop_rect else video_ctx.width
            fh = crop_rect.h if crop_rect else video_ctx.height
            gw, gh = get_graph_size(fw, fh)  # noqa: PU001
            self.graph_renderer = GraphOverlay(
                data=self.aligned.speed,
                fps=video_ctx.fps,
                width=gw,
                height=gh,
                time_window_sec=overlay_config.graph.time_window,
                timestamps=self.aligned.timestamps,
            )

    def render_overlay(
        self, img: np.ndarray | None, frame_index: int
    ) -> CVFrame | None:
        if img is None:
            return None
        tel = self.aligned.at_index(frame_index)
        graph_img = (
            self.graph_renderer.get_frame_overlay(frame_index)
            if (self.graph_renderer and overlay_config.graph.enabled)
            else None
        )
        op_label = f"Оператор: {self.data.operator}" if self.data.operator else ""
        smp_label = f"Образец: {self.data.sample}" if self.data.sample else ""
        add_txt = (
            overlay_config.additional_text
            if overlay_config.additional_text_enabled
            else None
        )
        return make_frame(
            img=img,
            crop_rect=self.crop_rect,
            time_sec=float(self.aligned.timestamps[frame_index]),
            emf=tel.emf,
            temp=tel.temp,
            temp_speed=tel.speed,
            graph_img=graph_img,
            operator_name=op_label,
            sample_name=smp_label,
            add_text=add_txt,
        )


class CVProcessor(QtCore.QObject):
    progress_signal = QtCore.Signal(object)
    fps_signal = QtCore.Signal(float)

    def __init__(
        self,
        video_path: Path,
        data: VideoMeasurementData,
        path_output: Path,
        timeline: TimelineSelection,
        crop_rect: RectangleGeometry | None = None,
    ) -> None:
        super().__init__()
        self.video_path = video_path
        self.data = data
        self.path_output = path_output
        self.timeline = timeline
        self.crop_rect = crop_rect
        self.is_interrupted = False

    def stop(self) -> None:
        self.is_interrupted = True

    def run(self) -> None:
        video_ctx = VideoContext.open(self.video_path)
        renderer = FrameRenderer(
            video_ctx=video_ctx,
            data=self.data,
            timestamps=self.timeline.kept_timestamps_sec,
            crop_rect=self.crop_rect,
            graph_enabled=overlay_config.graph.enabled,
        )
        out_w = ensure_even(self.crop_rect.w if self.crop_rect else video_ctx.width)
        out_h = ensure_even(self.crop_rect.h if self.crop_rect else video_ctx.height)

        script_text = build_vfr_setpts_script_content(self.timeline.kept_timestamps_sec)
        script_file = (
            TempDirManager.get_temp_dir() / f"vfr_setpts_{uuid.uuid4().hex}.txt"
        )
        script_file.parent.mkdir(parents=True, exist_ok=True)
        script_file.write_text(script_text, encoding="utf-8")

        enc = overlay_config.video_encoding
        ffmpeg_bin = resolve_ffmpeg_binary("ffmpeg")
        cmd = [
            ffmpeg_bin,
            "-y",
            "-threads",
            "1",
            "-f",
            "rawvideo",
            "-vcodec",
            "rawvideo",
            "-s",
            f"{out_w}x{out_h}",
            "-pix_fmt",
            "bgr24",
            "-r",
            "1000",
            "-i",
            "-",
            "-/filter:v",
            str(script_file),
            "-c:v",
            enc.codec,
            *build_codec_args(enc.codec, enc.crf, enc.preset),
            "-pix_fmt",
            enc.pix_fmt,
            "-fps_mode",
            "vfr",
            str(self.path_output),
        ]
        log.bind(
            ffmpeg=ffmpeg_bin,
            codec=enc.codec,
            resolution=f"{out_w}x{out_h}",
            frames=len(self.timeline.source_frame_indices),
            output=str(self.path_output),
            cmd=" ".join(cmd),
        ).info("Starting FFmpeg video export process")
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        stderr_lines: list[str] = []

        def _read_stderr() -> None:
            if proc.stderr is None:
                return
            for raw_ln in proc.stderr:
                decoded = raw_ln.decode("utf-8", errors="replace").rstrip()
                if decoded:
                    stderr_lines.append(decoded)

        stderr_thread = threading.Thread(target=_read_stderr, daemon=True)
        stderr_thread.start()

        num_threads = max(1, enc.render_threads)
        batch_size = max(4, num_threads * 2)
        source_indices = self.timeline.source_frame_indices
        max_frames = len(source_indices)

        def _worker(pair: tuple[int, np.ndarray]) -> tuple[int, CVFrame | None]:
            idx, raw_frame = pair
            return idx, renderer.render_overlay(raw_frame, idx)

        try:
            with ThreadPoolExecutor(max_workers=num_threads) as pool:
                for b_start in range(0, max_frames, batch_size):
                    if self.is_interrupted:
                        break
                    b_end = min(b_start + batch_size, max_frames)
                    t0 = time.perf_counter()
                    raw_items: list[tuple[int, np.ndarray]] = []
                    for kept_i in range(b_start, b_end):
                        src_idx = int(source_indices[kept_i])
                        raw = video_ctx.read_frame(src_idx)
                        if raw is not None:
                            raw_items.append((kept_i, raw.copy()))
                    if not raw_items:
                        continue

                    results = sorted(
                        pool.map(_worker, raw_items),
                        key=lambda item: item[0],  # noqa: MI001
                    )
                    dt = time.perf_counter() - t0
                    if dt > 0:
                        self.fps_signal.emit(len(results) / dt)

                    for idx, frame in results:
                        if self.is_interrupted:
                            break
                        if frame is not None and proc.stdin is not None:
                            try:
                                proc.stdin.write(frame.image.tobytes())
                            except BrokenPipeError as pipe_exc:
                                stderr_thread.join(timeout=2.0)
                                tail = "\n".join(stderr_lines[-25:])
                                raise RuntimeError(
                                    f"Процесс FFmpeg неожиданно завершился при записи кадра {idx}.\n"
                                    f"Вывод FFmpeg (stderr):\n{tail}"
                                ) from pipe_exc
                            self.progress_signal.emit(
                                ProcessProgress(value=idx, frame=frame)
                            )
        finally:
            if proc.stdin is not None:
                with contextlib.suppress(OSError):
                    proc.stdin.close()
            if self.is_interrupted:
                proc.terminate()
            rc = proc.wait()
            stderr_thread.join(timeout=2.0)
            script_file.unlink(missing_ok=True)
            video_ctx.close()
            if not self.is_interrupted and rc != 0:
                tail = "\n".join(stderr_lines[-25:])
                raise RuntimeError(
                    f"FFmpeg завершился с кодом ошибки {rc}.\n"
                    f"Вывод FFmpeg (stderr):\n{tail}"
                )


@dataclass(frozen=True)
class _ValidatedExportInputs:
    video_in: Path
    video_out: Path
    data: VideoMeasurementData
    timeline: TimelineSelection


class VideoExportPipeline(QtCore.QThread):
    stage_progress = QtCore.Signal(object)
    stage_finished = QtCore.Signal(tuple)
    work_finished = QtCore.Signal(object)
    fps_updated = QtCore.Signal(float)

    def __init__(self, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self.data: VideoMeasurementData | None = None
        self.video_path_input: Path | None = None
        self.video_path_output: Path | None = None
        self.crop_rect: RectangleGeometry | None = None
        self.timeline: TimelineSelection | None = None
        self.cv_agent: CVProcessor | None = None

    def stop(self) -> None:
        self.requestInterruption()
        if self.cv_agent is not None:
            self.cv_agent.stop()

    def _validated_inputs(self) -> _ValidatedExportInputs:
        if (
            self.video_path_input is None
            or self.video_path_output is None
            or self.data is None
            or self.timeline is None
            or self.timeline.status is OverlapStatus.NONE
        ):
            raise ValueError(
                "Не заданы входные данные или отсутствует пересечение шкал."
            )
        return _ValidatedExportInputs(
            video_in=self.video_path_input,
            video_out=self.video_path_output,
            data=self.data,
            timeline=self.timeline,
        )

    def run(self) -> None:
        try:
            inputs = self._validated_inputs()
            self.stage_finished.emit(
                (max(1, inputs.timeline.kept_frames - 1), "1/1", "frame")
            )
            self.cv_agent = CVProcessor(
                video_path=inputs.video_in,
                data=inputs.data,
                path_output=inputs.video_out,
                timeline=inputs.timeline,
                crop_rect=self.crop_rect,
            )
            self.cv_agent.progress_signal.connect(self.stage_progress.emit)
            self.cv_agent.fps_signal.connect(self.fps_updated.emit)
            self.cv_agent.run()
            self.work_finished.emit(ProcessResult(is_success=True))
        except Exception as exc:  # noqa: BLE001
            log.opt(exception=True).bind(error=repr(exc)).error(
                "Video export pipeline failed"
            )
            self.work_finished.emit(
                ProcessResult(
                    is_success=False,
                    traceback_msg=traceback.format_exc(),
                    error_message=str(exc),
                )
            )
