from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore

from fusion_analysis.helpers import find_nearest
from fusion_analysis.onset_math import (
    OnsetComputationResult,
    OnsetMethod,
    compute_robust_onset,
)
from fusion_analysis.plot_items import MyAnn, _BaseCurveItem

if TYPE_CHECKING:
    from fusion_analysis.peak_items import Peak


class OnsetLine(_BaseCurveItem):
    xb: float

    def __init__(
        self,
        peak: Peak,
        ci: int,
        bi: int,
        is_onset: bool,
        method: OnsetMethod | str = OnsetMethod.SAVGOL,
        window_pts: int = 0,
        search_t1_time: float | None = None,
        search_t2_time: float | None = None,
        result: OnsetComputationResult | None = None,
    ) -> None:
        self.peak = peak
        self.temp_axis = peak.temp_axis
        self.label_enabled = True
        self.label_dta_enabled = False
        self.is_onset = is_onset
        self.method = OnsetMethod(method)
        self.window_pts = int(window_pts)
        self.search_t1_time = search_t1_time
        self.search_t2_time = search_t2_time
        xaxis = peak.segment.xaxis
        self.label_time_enabled = xaxis == "Time"
        self.label_temp_enabled = not self.label_time_enabled
        self.ci = ci
        self.bi = bi
        self.uncertainty_x = result.uncertainty_x if result is not None else None
        self.base_seg_x = result.base_seg_x if result is not None else None
        self.base_seg_y = result.base_seg_y if result is not None else None

        if result is not None:
            x_b, y_b = result.x_onset, result.y_onset
            x_c, y_c = result.x_tangent, result.y_tangent
            x_arr = self.peak.df[xaxis]
            order = np.argsort(x_arr)
            t_interp = float(np.interp(x_b, x_arr[order], self.peak.df["Time"][order]))
            temp_interp = float(
                np.interp(x_b, x_arr[order], self.peak.df[self.temp_axis][order])
            )
            self.info = {
                self.temp_axis: float(x_b if xaxis == self.temp_axis else temp_interp),
                "Time": round(float(x_b if xaxis == "Time" else t_interp), 5),
                "DTA": round(float(y_b), 5),
            }
        else:
            self.info = {
                self.temp_axis: float(self.peak.df_baseline[self.temp_axis][bi]),
                "Time": round(float(self.peak.df_baseline["Time"][bi]), 5),
                "DTA": round(float(self.peak.df_baseline["DTA"][bi]), 5),
            }
            x_b = self.info[xaxis]
            x_c = float(self.peak.df[xaxis][ci])
            y_b = self.info["DTA"]
            y_c = float(self.peak.df["DTA"][ci])

        self.x_onset = float(x_b)
        self.y_onset = float(y_b)
        self.x_tangent = float(x_c)
        self.y_tangent = float(y_c)
        self.units: dict[str, str] = {
            self.temp_axis: self.peak.segment.plotter.get_units(self.temp_axis),
            "Time": self.peak.segment.plotter.get_units("Time"),
            "DTA": self.peak.segment.plotter.get_units(self.peak.segment.channel_name),
        }
        self.xb = float(x_b)
        self.t = "Начало" if is_onset else "Конец"
        self.ann: MyAnn = None  # type: ignore[assignment]
        self.base_fit_curve: pg.PlotCurveItem | None = None
        super().__init__(
            xdata=np.array([x_b, x_c], dtype=float),
            ydata=np.array([y_b, y_c], dtype=float),
            color=self.peak.segment.get_color(),
            lw=1.8,
        )
        if self.base_seg_x is not None and self.base_seg_y is not None:
            self.base_fit_curve = pg.PlotCurveItem(
                np.array(self.base_seg_x, dtype=float),
                np.array(self.base_seg_y, dtype=float),
                pen=pg.mkPen(self._color, width=1.4, style=QtCore.Qt.PenStyle.DashLine),
            )
        xy = (x_b, y_b)
        self.ann = MyAnn(
            parent=self,
            text=self.format_label_text(xaxis),
            xy=xy,
            xytext=xy,
            color=self.peak.segment.get_color(),
        )
        self.shifty(self.peak.segment.dy)

    def anchor_x(self, _xaxis: str) -> float:
        return self.xb

    def format_label_text(self, xaxis: str | None = None) -> str:
        ax = xaxis if xaxis is not None else self.peak.segment.xaxis
        val = self.info.get(ax, self.xb)
        unc_part = (
            f" ± {self.uncertainty_x:.2f}"
            if self.uncertainty_x is not None and self.uncertainty_x > 0.0
            else ""
        )
        return f"{self.t}: {val:.2f}{unc_part} {self.units.get(ax, '')}".strip()

    def attach_to(self, vb: pg.ViewBox) -> None:
        super().attach_to(vb)
        if self.base_fit_curve is not None:
            vb.addItem(self.base_fit_curve)
        self.ann.attach_to(vb)

    def detach(self) -> None:
        if self.vb is not None and self.base_fit_curve is not None:
            self.vb.removeItem(self.base_fit_curve)
        super().detach()
        self.ann.detach()

    def shifty(self, dy: float) -> None:
        self.set_ydata(self.get_ydata() - dy)
        if self.base_fit_curve is not None and self.base_seg_y is not None:
            y0, y1 = self.base_seg_y
            self.base_fit_curve.setData(
                np.array(self.base_seg_x, dtype=float),
                np.array([y0 - self.peak.y_shift, y1 - self.peak.y_shift], dtype=float),
                skipFiniteCheck=True,
            )
        self.ann.shifty(dy)

    def updateXdata(self, xaxis: str) -> None:
        self.xb = self.info[xaxis]
        if self.search_t1_time is not None and self.search_t2_time is not None:
            x_arr = self.peak.df[xaxis]
            i_lo = find_nearest(self.peak.df["Time"], self.search_t1_time)
            i_hi = find_nearest(self.peak.df["Time"], self.search_t2_time)
            baseline_expr = (
                self.peak.baseline_time_expr
                if xaxis == "Time"
                else self.peak.baseline_temp_expr
            )
            res = compute_robust_onset(
                x1=float(x_arr[i_lo]),
                x2=float(x_arr[i_hi]),
                data_x=x_arr,
                data_y=self.peak.df["DTA"],
                expr_baseline=baseline_expr,
                is_onset=self.is_onset,
                peak_exo=self.peak.peak_exo,
                method=self.method,
                window_pts=self.window_pts,
            )
            self.xb = res.x_onset
            self.uncertainty_x = res.uncertainty_x
            self.set_data(
                [res.x_onset, res.x_tangent],
                [res.y_onset - self.peak.y_shift, res.y_tangent - self.peak.y_shift],
            )
            if self.base_fit_curve is not None and res.base_seg_x and res.base_seg_y:
                self.base_seg_x = res.base_seg_x
                self.base_seg_y = res.base_seg_y
                self.base_fit_curve.setData(
                    np.array(res.base_seg_x, dtype=float),
                    np.array(
                        [
                            res.base_seg_y[0] - self.peak.y_shift,  # noqa: MI001
                            res.base_seg_y[1] - self.peak.y_shift,  # noqa: MI001
                        ],
                        dtype=float,
                    ),
                    skipFiniteCheck=True,
                )
        else:
            xc = float(self.peak.df[xaxis][self.ci])
            yb = float(self.peak.df_baseline["DTA"][self.bi]) - self.peak.y_shift
            yc = float(self.peak.df["DTA"][self.ci]) - self.peak.y_shift
            self.set_data([self.xb, xc], [yb, yc])
        self.ann.updateXdata(xaxis)

    def set_visible(self, b: bool) -> None:
        self.ann.set_visible(b)
        if self.base_fit_curve is not None:
            self.base_fit_curve.setVisible(bool(b))
        super().set_visible(b)

    def remove(
        self,
        redraw: bool = False,
        exclude_from_list: bool = True,
    ) -> None:
        _ = redraw
        if exclude_from_list and self in self.peak.onset_lines:
            self.peak.onset_lines.remove(self)
        if self in self.peak.segment.plotter.items:
            self.peak.segment.plotter.items.remove(self)
        if self.ann in self.peak.segment.plotter.items:
            self.peak.segment.plotter.items.remove(self.ann)
        self.detach()

    def set_color(self, color: Any) -> None:
        if self.ann is not None:
            self.ann.set_color(color)
        super().set_color(color)
        if self.base_fit_curve is not None:
            self.base_fit_curve.setPen(
                pg.mkPen(self._color, width=1.4, style=QtCore.Qt.PenStyle.DashLine)
            )
