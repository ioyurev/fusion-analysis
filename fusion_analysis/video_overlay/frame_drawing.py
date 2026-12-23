from __future__ import annotations

from typing import NamedTuple

import numpy as np
from PySide6 import QtCore, QtGui

from fusion_analysis.video_overlay.models import (
    BG_ALPHA,
    Alignment,
    RectangleGeometry,
    ensure_even,
    overlay_config,
)


class FrameSize(NamedTuple):
    width: int
    height: int


class CVFrame:
    """Кадр видео в формате BGR888 с отрисовкой плашек и текста через QPainter."""

    def __init__(self, image: np.ndarray) -> None:
        self.image = np.ascontiguousarray(image, dtype=np.uint8)
        self._update_size()

    def _update_size(self) -> None:
        h, w = self.image.shape[:2]  # noqa: PU001
        self.size = FrameSize(int(w), int(h))

    def to_pixmap(self) -> QtGui.QPixmap:
        h, w = self.image.shape[:2]  # noqa: PU001
        stride = int(self.image.strides[0])  # noqa: MI001
        q_img = QtGui.QImage(
            self.image.data,
            w,
            h,
            stride,
            QtGui.QImage.Format.Format_BGR888,
        )
        return QtGui.QPixmap.fromImage(q_img.copy())

    def crop(self, x: int, y: int, w: int, h: int) -> None:
        self.image = np.ascontiguousarray(
            self.image[y : y + h, x : x + w].copy(), dtype=np.uint8
        )
        self._update_size()

    def crop_by_rect(self, rect: RectangleGeometry) -> None:
        h, w = self.image.shape[:2]  # noqa: PU001
        x = ensure_even(max(0, min(rect.x, w - 2)))
        y = ensure_even(max(0, min(rect.y, h - 2)))
        crop_w = ensure_even(max(10, min(rect.w, w - x)))
        crop_h = ensure_even(max(10, min(rect.h, h - y)))
        self.crop(x, y, crop_w, crop_h)

    def put_img(
        self,
        overlay_img: np.ndarray,
        x: int,
        y: int,
        align: Alignment = Alignment.TOP_LEFT,
    ) -> np.ndarray:
        bg_h, bg_w = self.image.shape[:2]  # noqa: PU001
        img_h, img_w = overlay_img.shape[:2]  # noqa: PU001

        if align is Alignment.TOP_RIGHT:
            x -= img_w
        elif align is Alignment.BOTTOM_LEFT:
            y -= img_h
        elif align is Alignment.BOTTOM_RIGHT:
            x -= img_w
            y -= img_h

        x1, y1 = max(x, 0), max(y, 0)
        x2, y2 = min(x + img_w, bg_w), min(y + img_h, bg_h)
        if x1 >= x2 or y1 >= y2:
            return self.image

        ix1, iy1 = x1 - x, y1 - y
        ix2, iy2 = ix1 + (x2 - x1), iy1 + (y2 - y1)
        cropped = overlay_img[iy1:iy2, ix1:ix2]
        roi = self.image[y1:y2, x1:x2]

        if cropped.shape[2] == 4:  # noqa: MI001
            alpha = cropped[:, :, 3:4].astype(np.float32) / 255.0
            color = cropped[:, :, :3].astype(np.float32)
        else:
            alpha = np.ones_like(roi[:, :, 0:1], dtype=np.float32)
            color = cropped.astype(np.float32)

        blended = color * alpha + roi.astype(np.float32) * (1.0 - alpha)
        self.image[y1:y2, x1:x2] = blended.astype(np.uint8)
        return self.image

    def put_text(
        self,
        text: str,
        xy: tuple[int, int],
        align: Alignment,
        small: bool = False,
    ) -> tuple[int, int, int, int]:
        px_size = (
            overlay_config.text.additional_size
            if small
            else overlay_config.text.main_size
        )
        pad = overlay_config.text.bg_padding
        h, w = self.image.shape[:2]  # noqa: PU001
        stride = int(self.image.strides[0])  # noqa: MI001

        q_img = QtGui.QImage(
            self.image.data,
            w,
            h,
            stride,
            QtGui.QImage.Format.Format_BGR888,
        )
        painter = QtGui.QPainter(q_img)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QtGui.QPainter.RenderHint.TextAntialiasing)

        font = QtGui.QFont("Segoe UI")
        font.setPixelSize(max(10, int(px_size)))
        painter.setFont(font)
        fm = QtGui.QFontMetrics(font)
        tw = fm.horizontalAdvance(text)
        ascent = fm.ascent()
        descent = fm.descent()

        x, y = xy
        if align is Alignment.TOP_LEFT:
            org_x, org_y = x, y + ascent
        elif align is Alignment.TOP_RIGHT:
            org_x, org_y = x - tw, y + ascent
        elif align is Alignment.BOTTOM_LEFT:
            org_x, org_y = x, y - descent
        elif align is Alignment.BOTTOM_RIGHT:
            org_x, org_y = x - tw, y - descent
        else:
            org_x, org_y = x, y + ascent

        x1 = max(0, org_x - pad)
        y1 = max(0, org_y - ascent - pad)
        x2 = min(w, org_x + tw + pad)
        y2 = min(h, org_y + descent + pad)

        if x2 > x1 and y2 > y1:
            painter.fillRect(
                x1,
                y1,
                x2 - x1,
                y2 - y1,
                QtGui.QColor(63, 63, 63, int(255 * BG_ALPHA)),
            )
        painter.setPen(QtGui.QColor(255, 255, 0))
        painter.drawText(org_x, org_y, text)
        painter.end()
        return (x1, y1, x2, y2)


class GraphOverlay:
    """Быстрый потокобезопасный рендерер скользящего графика скорости dT/dt на QPainter."""

    def __init__(
        self,
        data: np.ndarray,
        fps: float,
        width: int,
        height: int,
        time_window_sec: float = 30.0,
        timestamps: np.ndarray | None = None,
    ) -> None:
        self.data = np.nan_to_num(data, nan=0.0, posinf=0.0, neginf=0.0)
        self.fps = max(1.0, float(fps))
        self.time_window_sec = time_window_sec
        self.window_frames = int(time_window_sec * self.fps)
        self.width = width
        self.height = height

        if timestamps is not None and len(timestamps) > 0:
            first_ts, *_ = timestamps
            self.t_full = timestamps - float(first_ts)
        else:
            self.t_full = np.arange(len(data), dtype=float) / self.fps

    def get_frame_overlay(self, current_idx: int) -> np.ndarray:
        w, h = self.width, self.height
        img = QtGui.QImage(w, h, QtGui.QImage.Format.Format_ARGB32)
        img.fill(QtGui.QColor(63, 63, 63, int(255 * BG_ALPHA)))

        painter = QtGui.QPainter(img)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QtGui.QPainter.RenderHint.TextAntialiasing)

        yellow = QtGui.QColor(255, 255, 0)
        font_px = max(10, int(overlay_config.text.additional_size * 0.55))
        font = QtGui.QFont("Segoe UI")
        font.setPixelSize(font_px)
        painter.setFont(font)

        cur_t = (
            float(self.t_full[current_idx])
            if current_idx < len(self.t_full)
            else current_idx / self.fps
        )
        x_min = 0.0 if cur_t <= self.time_window_sec else cur_t - self.time_window_sec
        x_max = max(cur_t, x_min + 0.1)

        start_idx = max(0, current_idx - self.window_frames)
        end_idx = min(len(self.data), current_idx + 1)
        vis_y = self.data[start_idx:end_idx]
        vis_t = self.t_full[start_idx:end_idx]
        if len(vis_y) > 0:
            y_min, y_max = float(vis_y.min()), float(vis_y.max())
            margin = (y_max - y_min) * 0.1 or 1.0
            y_min -= margin
            y_max += margin
        else:
            y_min, y_max = -1.0, 1.0

        y_max_s, y_min_s = f"{y_max:.1f}", f"{y_min:.1f}"
        fm = QtGui.QFontMetrics(font)
        label_w = max(fm.horizontalAdvance(y_max_s), fm.horizontalAdvance(y_min_s))
        left_m = max(int(w * 0.18), label_w + 8)
        right_m = int(w * 0.95)
        top_m = int(h * 0.12)
        bot_m = int(h * 0.86)
        plot_w = max(10, right_m - left_m)
        plot_h = max(10, bot_m - top_m)

        painter.setPen(QtGui.QPen(yellow, 1.0))
        painter.drawRect(left_m, top_m, plot_w, plot_h)
        painter.drawText(left_m, max(font_px, top_m - 4), "dT/dt (°C/s)")
        painter.drawText(left_m + plot_w // 2 - 10, h - 4, "t(s)")
        painter.drawText(2, top_m + font_px, y_max_s)
        painter.drawText(2, bot_m, y_min_s)

        if len(vis_t) >= 2:
            xs = left_m + ((vis_t - x_min) / (x_max - x_min)) * plot_w
            ys = bot_m - ((vis_y - y_min) / (y_max - y_min)) * plot_h
            painter.setClipRect(left_m, top_m, plot_w, plot_h)
            painter.setPen(QtGui.QPen(yellow, float(overlay_config.graph.line_width)))
            poly = QtGui.QPolygonF(
                [
                    QtCore.QPointF(float(px), float(py))
                    for px, py in zip(xs, ys, strict=True)
                ]
            )
            painter.drawPolyline(poly)
            painter.setClipping(False)

            last_x = float(xs[-1])  # noqa: MI001
            last_y = float(ys[-1])  # noqa: MI001
            r = max(3, int(overlay_config.graph.marker_size))
            painter.setBrush(QtGui.QBrush(QtGui.QColor(255, 0, 0)))
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.drawEllipse(QtCore.QPointF(last_x, last_y), r, r)

        painter.end()
        ptr = img.constBits()
        return np.frombuffer(ptr, dtype=np.uint8).reshape((h, w, 4)).copy()


def make_frame(
    img: np.ndarray,
    crop_rect: RectangleGeometry | None,
    time_sec: float,
    emf: float,
    temp: float | None,
    temp_speed: float | None,
    graph_img: np.ndarray | None,
    operator_name: str,
    sample_name: str,
    add_text: str | None,
) -> CVFrame:
    cvframe = CVFrame(image=img)
    if crop_rect is not None:
        cvframe.crop_by_rect(crop_rect)

    if graph_img is not None and graph_img.ndim == 3:
        gh, gw = graph_img.shape[:2]  # noqa: PU001
        fh, fw = cvframe.image.shape[:2]  # noqa: PU001
        x_off = fw - gw
        y_off = overlay_config.text.margin_y
        if x_off >= 0 and y_off >= 0 and y_off + gh <= fh:
            cvframe.put_img(graph_img, x_off, y_off, align=Alignment.TOP_LEFT)

    mx = overlay_config.text.margin_x
    my = overlay_config.text.margin_y
    ls = overlay_config.text.line_spacing
    top_y = my

    if overlay_config.text.show_time:
        mins, secs = divmod(max(0.0, time_sec), 60.0)  # noqa: PU001
        _, _, _, bottom_y = cvframe.put_text(  # noqa: PU001
            f"t: {mins:02.0f}:{secs:04.1f}", (mx, top_y), Alignment.TOP_LEFT
        )
        top_y = bottom_y + ls

    if overlay_config.text.show_emf:
        _, _, _, bottom_y = cvframe.put_text(  # noqa: PU001
            f"E(мВ): {emf:.2f}", (mx, top_y), Alignment.TOP_LEFT
        )
        top_y = bottom_y + ls

    if overlay_config.text.show_temp and temp is not None:
        _, _, _, bottom_y = cvframe.put_text(  # noqa: PU001
            f"T(°C): {temp:.0f}", (mx, top_y), Alignment.TOP_LEFT
        )
        top_y = bottom_y + ls

    if overlay_config.text.show_speed and temp_speed is not None:
        cvframe.put_text(
            f"dT/dt(°C/с): {temp_speed:.2f}", (mx, top_y), Alignment.TOP_LEFT
        )

    bot_y = cvframe.size.height - my
    if add_text and overlay_config.additional_text_enabled:
        _, top_b, _, _ = cvframe.put_text(  # noqa: PU001
            add_text, (mx, bot_y), Alignment.BOTTOM_LEFT, small=True
        )
        bot_y = top_b - ls

    if overlay_config.text.show_operator and operator_name:
        _, top_b, _, _ = cvframe.put_text(  # noqa: PU001
            operator_name, (mx, bot_y), Alignment.BOTTOM_LEFT, small=True
        )
        bot_y = top_b - ls

    if overlay_config.text.show_sample and sample_name:
        cvframe.put_text(sample_name, (mx, bot_y), Alignment.BOTTOM_LEFT)

    return cvframe
