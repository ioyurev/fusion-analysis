from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
from PySide6 import QtCore

from fusion_analysis.helpers import (
    centered_moving_average,
    derivative_data,
    find_nearest,
    second_derivative_data,
)
from fusion_analysis.measurement_data import (
    SegmentTable,
    ThermalType,
    classify_segment_thermal_type,
)
from fusion_analysis.peak_items import Peak
from fusion_analysis.plot_items import LW, _BaseCurveItem

if TYPE_CHECKING:
    from fusion_analysis.plotter import Plotter


class CurveSegment(_BaseCurveItem):
    """Равноправная кривая любого канала сегмента (поддерживает сдвиг, пики, онсеты и сглаживание)."""

    parent_segment: SegmentDTA

    def __init__(
        self,
        xdata: np.ndarray,
        ydata: np.ndarray,
        parent_segment: SegmentDTA | None,
        channel_name: str,
        color: Any,
        lw: float = LW,
        pen_style: QtCore.Qt.PenStyle = QtCore.Qt.PenStyle.SolidLine,
        is_derivative: bool = False,
        deriv_source_col: str = "",
        deriv_order: int = 1,
    ) -> None:
        self.parent_segment = (
            parent_segment if parent_segment is not None else self  # type: ignore[assignment]
        )
        self.channel_name = channel_name
        self.y_col = channel_name
        self.is_derivative = is_derivative
        self.deriv_source_col = deriv_source_col
        self.deriv_order = deriv_order
        self.dy: float = 0.0
        self.peaks: list[Peak] = []
        super().__init__(
            xdata=xdata,
            ydata=ydata,
            color=color,
            lw=lw,
            pen_style=pen_style,
        )

    @property
    def plotter(self) -> Plotter:
        return self.parent_segment._plotter  # noqa: SLF001 — внутреннее поле SegmentDTA в общей иерархии

    @property
    def df(self) -> SegmentTable:
        return self.parent_segment._df  # noqa: SLF001 — внутреннее поле SegmentDTA в общей иерархии

    @property
    def temp_axis(self) -> str:
        return self.parent_segment._temp_axis  # noqa: SLF001 — внутреннее поле SegmentDTA в общей иерархии

    @property
    def xaxis(self) -> str:
        return self.parent_segment._xaxis  # noqa: SLF001 — внутреннее поле SegmentDTA в общей иерархии

    @property
    def y_offset(self) -> float:
        return -self.dy

    def set_y_shift(self, offset_units: float) -> None:
        """Устанавливает вертикальный сдвиг кривой в физических единицах канала."""
        target_dy = -float(offset_units)
        delta_dy = target_dy - self.dy
        if abs(delta_dy) < 1e-12:
            return
        self.dy = target_dy
        self.set_ydata(self.get_ydata() - delta_dy)
        for peak in self.peaks:
            peak.shifty(delta_dy)

    def shifty(self, dy: float) -> None:
        self.set_y_shift(self.y_offset - dy / 10.0)

    def addPeak(self, t1: float, t2: float, baseline_type: int) -> Peak:
        peak = Peak(segment=self, t1=t1, t2=t2, baseline_type=baseline_type)
        self.peaks.append(peak)
        target_vb = self.vb if self.vb is not None else self.plotter.main_vb
        peak.attach_to(target_vb)
        return peak

    def peaksSetData(self, xaxis: str) -> None:
        for peak in self.peaks:
            peak.set_data(xaxis=xaxis)

    def sync_curve_axes(self, xaxis: str) -> None:
        if xaxis in self.df and self.channel_name in self.df:
            self.set_data(self.df[xaxis], self.df[self.channel_name] - self.dy)
            self.peaksSetData(xaxis)

    def set_visible(self, b: bool) -> None:
        super().set_visible(b)
        for peak in self.peaks:
            peak.set_visible(b)

    def set_color(self, color: Any) -> None:
        for peak in self.peaks:
            peak.set_edgecolor(color)
        super().set_color(color)

    def detach_all(self) -> None:
        self.detach()
        for pk in self.peaks:
            pk.detach()

    def remove(self, redraw: bool = False) -> None:
        _ = redraw
        for pk in list(self.peaks):
            pk.remove()
        self.detach()
        if self in self.plotter.items:
            self.plotter.items.remove(self)
        self.parent_segment.curves.pop(self.channel_name, None)
        self.plotter.on_remove()


class SegmentDTA(CurveSegment):
    """Временной сегмент измерения, содержащий словарь всех своих кривых curves."""

    mass_segment: CurveSegment

    def __init__(
        self,
        df: SegmentTable,
        plotter: Plotter,
        index: int,
        thermal_type: ThermalType | int,
        color: Any,
        temp_axis: str = "Temp.",
    ) -> None:
        self._plotter = plotter
        self.thermal_type = thermal_type
        self.index = index
        self._temp_axis = temp_axis
        self._xaxis = "Time"
        seg_copy: SegmentTable = {
            k: np.asarray(v, dtype=float).copy() for k, v in df.items()
        }
        self._df = seg_copy
        primary_col: str = (
            "DTA"
            if "DTA" in seg_copy
            else (
                temp_axis
                if temp_axis in seg_copy
                else next(
                    (k for k in seg_copy if k != "Time" and not k.startswith("__")),
                    "Time",
                )
            )
        )
        super().__init__(
            xdata=seg_copy["Time"],
            ydata=seg_copy[primary_col],
            parent_segment=None,
            channel_name=primary_col,
            color=color,
            lw=LW,
        )
        self.curves: dict[str, CurveSegment] = {primary_col: self}

        self.temp_segment = CurveSegment(
            xdata=seg_copy["Time"],
            ydata=seg_copy[self._temp_axis],
            parent_segment=self,
            channel_name=self._temp_axis,
            color="#EF4444",
            lw=1.5,
        )
        if self._temp_axis not in self.curves:
            self.curves[self._temp_axis] = self.temp_segment

        self.has_massdata = "Mass" in seg_copy
        if self.has_massdata:
            self.mass_segment = CurveSegment(
                xdata=seg_copy["Time"],
                ydata=seg_copy["Mass"],
                parent_segment=self,
                channel_name="Mass",
                color="#16A34A",
                lw=1.4,
            )
            self.curves["Mass"] = self.mass_segment

        self.deriv_channel = primary_col
        d_col_name = f"d({self.deriv_channel})/d({self._xaxis})"
        init_d = derivative_data(seg_copy["Time"], seg_copy[primary_col])
        self.dsegment = CurveSegment(
            xdata=seg_copy[self._xaxis],
            ydata=init_d,
            parent_segment=self,
            channel_name=d_col_name,
            color="#64748B",
            lw=1.3,
            pen_style=QtCore.Qt.PenStyle.DashLine,
            is_derivative=True,
            deriv_source_col=primary_col,
            deriv_order=1,
        )
        self.dsegment.set_visible(False)

        for extra_col, arr in list(seg_copy.items()):
            if (
                extra_col not in ("Time", primary_col, self._temp_axis, "Mass")
                and not extra_col.startswith("__")
                and extra_col not in self.curves
            ):
                is_d = extra_col.startswith("d")
                extra_color = (
                    "#8B5CF6"
                    if is_d
                    else ("#0D9488" if extra_col == "Temp. 2" else "#0284C7")
                )
                c_seg = CurveSegment(
                    xdata=seg_copy["Time"],
                    ydata=arr,
                    parent_segment=self,
                    channel_name=extra_col,
                    color=extra_color,
                    lw=1.4,
                    pen_style=(
                        QtCore.Qt.PenStyle.DashLine
                        if is_d
                        else QtCore.Qt.PenStyle.SolidLine
                    ),
                    is_derivative=is_d,
                )
                self.curves[extra_col] = c_seg

    def add_or_update_derivative_curve(
        self,
        source_col: str,
        xaxis: str,
        order: int = 1,
    ) -> CurveSegment:
        col_name = (
            f"d({source_col})/d({xaxis})"
            if order == 1
            else f"d²({source_col})/d({xaxis})²"
        )
        x_arr = np.asarray(self._df[xaxis], dtype=float)
        y_arr = np.asarray(self._df[source_col], dtype=float)
        raw_d = (
            derivative_data(x_arr, y_arr)
            if order == 1
            else second_derivative_data(x_arr, y_arr)
        )
        self._df[f"__raw__{col_name}"] = raw_d.copy()
        d_win = int(getattr(self._plotter, "smoothing_windows", {}).get(col_name, 1))
        d_arr = centered_moving_average(raw_d, 10 * d_win) if d_win > 1 else raw_d
        self._df[col_name] = d_arr.copy()

        palette = ("#64748B", "#8B5CF6", "#D97706", "#0D9488", "#EC4899")
        deriv_count = sum(1 for c in self.curves.values() if c.is_derivative)
        color = palette[deriv_count % len(palette)]

        if col_name in self.curves:
            c_seg = self.curves[col_name]
            c_seg.deriv_source_col = source_col
            c_seg.deriv_order = order
            c_seg.set_data(x_arr, d_arr)
            c_seg.set_visible(True)
        else:
            c_seg = CurveSegment(
                xdata=x_arr,
                ydata=d_arr,
                parent_segment=self,
                channel_name=col_name,
                color=color,
                lw=1.4,
                pen_style=QtCore.Qt.PenStyle.DashLine,
                is_derivative=True,
                deriv_source_col=source_col,
                deriv_order=order,
            )
            c_seg.set_visible(True)
            self.curves[col_name] = c_seg
        self.dsegment = c_seg
        self.deriv_channel = source_col
        return c_seg

    def recompute_dependent_derivatives(
        self, changed_col: str, xaxis: str
    ) -> list[str]:
        updated: list[str] = []
        queue = [changed_col]
        visited: set[str] = set()
        while queue:
            src = queue.pop(0)
            if src in visited:
                continue
            visited.add(src)
            for c_name, c_seg in list(self.curves.items()):
                if c_seg.is_derivative and (
                    c_seg.deriv_source_col == src
                    or c_name.startswith((f"d({src})/", f"d²({src})/"))
                ):
                    ord_v = 2 if c_name.startswith("d²(") else c_seg.deriv_order
                    src_col = c_seg.deriv_source_col or src
                    if src_col in self._df and xaxis in self._df:
                        self.add_or_update_derivative_curve(src_col, xaxis, order=ord_v)
                        updated.append(c_name)
                        queue.append(c_name)
        return updated

    def split(self, x: float) -> tuple[SegmentDTA, SegmentDTA]:
        i = find_nearest(self._df["Time"], x)
        offset_map = {ch_name: c_seg.y_offset for ch_name, c_seg in self.curves.items()}
        vis_map = {
            ch_name: c_seg.get_visible() for ch_name, c_seg in self.curves.items()
        }
        df1: SegmentTable = {k: v[:i].copy() for k, v in self._df.items()}
        df2: SegmentTable = {k: v[i:].copy() for k, v in self._df.items()}
        t_type1, _ = classify_segment_thermal_type(df1[self._temp_axis])  # noqa: PU001
        t_type2, _ = classify_segment_thermal_type(df2[self._temp_axis])  # noqa: PU001
        seg1 = SegmentDTA(
            df=df1,
            plotter=self._plotter,
            index=self.index,
            thermal_type=t_type1,
            color=self._plotter.resolve_segment_color(t_type1),
            temp_axis=self._temp_axis,
        )
        seg2 = SegmentDTA(
            df=df2,
            plotter=self._plotter,
            index=self.index + 1,
            thermal_type=t_type2,
            color=self._plotter.resolve_segment_color(t_type2),
            temp_axis=self._temp_axis,
        )
        for seg_new in (seg1, seg2):
            for ch_name, c_seg in seg_new.curves.items():
                if ch_name in offset_map and abs(offset_map[ch_name]) > 1e-12:
                    c_seg.set_y_shift(offset_map[ch_name])
                if ch_name in vis_map:
                    c_seg.set_visible(vis_map[ch_name])
        return seg1, seg2

    def set_visible_all(self, visible: bool) -> None:
        for curve in self.curves.values():
            curve.set_visible(bool(visible))

    def set_axes(self, xaxis: str, yaxis: str) -> None:
        target_y = yaxis if yaxis in self._df else self.y_col
        self.y_col = target_y
        self.channel_name = target_y
        self._xaxis = xaxis
        for curve in self.curves.values():
            curve.sync_curve_axes(xaxis)
        self.set_data(self._df[xaxis], self._df[target_y] - self.dy)

    def remove(self, redraw: bool = False) -> None:
        _ = redraw
        for curve in list(self.curves.values()):
            curve.detach_all()
        self._plotter.on_remove()
