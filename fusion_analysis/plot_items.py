from __future__ import annotations

from typing import Any, Protocol

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui

LW = 1.6


class _AnnotationTarget(Protocol):
    def anchor_x(self, xaxis: str) -> float: ...


def to_qcolor(color: Any) -> QtGui.QColor:
    if isinstance(color, QtGui.QColor):
        return color
    if isinstance(color, (tuple, list)) and len(color) >= 3:
        r_f, g_f, b_f, *_ = color
        if max(float(r_f), float(g_f), float(b_f)) <= 1.0:
            return QtGui.QColor(
                int(255 * float(r_f)),
                int(255 * float(g_f)),
                int(255 * float(b_f)),
            )
        return QtGui.QColor(int(r_f), int(g_f), int(b_f))
    return QtGui.QColor(str(color))


class _BaseCurveItem:
    """Базовая обёртка кривой PyQtGraph с поддержкой выделения и hit-test."""

    def __init__(
        self,
        xdata: np.ndarray,
        ydata: np.ndarray,
        color: Any,
        lw: float = LW,
        pen_style: QtCore.Qt.PenStyle = QtCore.Qt.PenStyle.SolidLine,
    ) -> None:
        self._xdata = np.asarray(xdata, dtype=float)
        self._ydata = np.asarray(ydata, dtype=float)
        self._color = to_qcolor(color)
        self._base_lw = float(lw)
        self._pen_style = pen_style
        self._picked = False
        self._dimmed = False
        self._visible = True
        self.xmin = float(self._xdata.min()) if len(self._xdata) else 0.0
        self.xmax = float(self._xdata.max()) if len(self._xdata) else 0.0
        self.curve = pg.PlotCurveItem(self._xdata, self._ydata, pen=self._make_pen())
        self.vb: pg.ViewBox | None = None

    def _make_pen(self) -> QtGui.QPen:
        w = self._base_lw + 2.0 if self._picked else self._base_lw
        pen_color = QtGui.QColor(self._color)
        pen_color.setAlpha(85 if self._dimmed else 255)
        return pg.mkPen(pen_color, width=w, style=self._pen_style)

    def set_dimmed(self, dimmed: bool) -> None:
        flag = bool(dimmed)
        if flag == self._dimmed:
            return
        self._dimmed = flag
        self.curve.setPen(self._make_pen())

    def attach_to(self, vb: pg.ViewBox) -> None:
        self.vb = vb
        vb.addItem(self.curve)

    def detach(self) -> None:
        if self.vb is not None:
            self.vb.removeItem(self.curve)
            self.vb = None

    def get_xdata(self) -> np.ndarray:
        return self._xdata

    def get_ydata(self) -> np.ndarray:
        return self._ydata

    def set_ydata(self, y: Any) -> None:
        self.set_data(self._xdata, y)

    def set_data(self, x: Any, y: Any) -> None:
        self._xdata = np.asarray(x, dtype=float)
        self._ydata = np.asarray(y, dtype=float)
        self.xmin = float(self._xdata.min()) if len(self._xdata) else 0.0
        self.xmax = float(self._xdata.max()) if len(self._xdata) else 0.0
        self.curve.setData(self._xdata, self._ydata, skipFiniteCheck=True)

    def get_visible(self) -> bool:
        return self._visible

    def set_visible(self, b: bool) -> None:
        self._visible = bool(b)
        self.curve.setVisible(self._visible)

    def get_color(self) -> str:
        return self._color.name()

    def set_color(self, color: Any) -> None:
        self._color = to_qcolor(color)
        self.curve.setPen(self._make_pen())

    def setPickEffect(self, active: bool) -> None:
        self._picked = bool(active)
        self.curve.setPen(self._make_pen())

    def hit_test(self, scene_pos: QtCore.QPointF) -> bool:
        if not self._visible or self.vb is None or not self.vb.isVisible():
            return False
        if len(self._xdata) == 0:
            return False
        pt = self.vb.mapSceneToView(scene_pos)
        vr = self.vb.viewRect()
        dx_tol = max(1e-9, vr.width() * 0.015)
        dy_tol = max(1e-9, vr.height() * 0.025)
        norm_d2 = ((self._xdata - pt.x()) / dx_tol) ** 2 + (
            (self._ydata - pt.y()) / dy_tol
        ) ** 2
        return bool(np.min(norm_d2) <= 1.0)


class MyAnn:
    """Перетаскиваемая подпись пика или онсета с соединительной линией на PyQtGraph."""

    def __init__(
        self,
        parent: Any,
        text: str,
        xy: tuple[float, float],
        xytext: tuple[float, float],
        color: Any = "#0284C7",
    ) -> None:
        self.parent = parent
        self._color = to_qcolor(color)
        self._text = text
        self.xy = (float(xy[0]), float(xy[1]))  # noqa: MI001
        self._pos = (float(xytext[0]), float(xytext[1]))  # noqa: MI001
        self._visible = True
        self.text_item = pg.TextItem(
            text=self._text, color=self._color, anchor=(0.5, 1.0)
        )
        self.text_item.setPos(*self._pos)
        self.leader_line = pg.PlotCurveItem(
            [self.xy[0], self._pos[0]],  # noqa: MI001
            [self.xy[1], self._pos[1]],  # noqa: MI001
            pen=pg.mkPen(self._color, width=0.9),
        )
        self.vb: pg.ViewBox | None = None

    def attach_to(self, vb: pg.ViewBox) -> None:
        self.vb = vb
        vb.addItem(self.leader_line)
        vb.addItem(self.text_item)

    def detach(self) -> None:
        if self.vb is not None:
            self.vb.removeItem(self.leader_line)
            self.vb.removeItem(self.text_item)
            self.vb = None

    def _sync_leader(self) -> None:
        self.text_item.setPos(*self._pos)
        self.leader_line.setData(
            np.array([self.xy[0], self._pos[0]], dtype=float),  # noqa: MI001
            np.array([self.xy[1], self._pos[1]], dtype=float),  # noqa: MI001
            skipFiniteCheck=True,
        )

    def set_position(self, pos: tuple[float, float]) -> None:
        self._pos = (float(pos[0]), float(pos[1]))  # noqa: MI001
        self._sync_leader()

    def set_text(self, text: str) -> None:
        self._text = str(text)
        self.text_item.setText(self._text, color=self._color)

    def shifty(self, dy: float) -> None:
        self.xy = (self.xy[0], self.xy[1] - dy)  # noqa: MI001
        self._pos = (self._pos[0], self._pos[1] - dy)  # noqa: MI001
        self._sync_leader()

    def updateXdata(self, xaxis: str | None = None) -> None:
        target: _AnnotationTarget = self.parent
        xb = target.anchor_x(xaxis or "Time")
        self.xy = (xb, self.xy[1])  # noqa: MI001
        self._pos = (xb, self._pos[1])  # noqa: MI001
        self._sync_leader()

    def set_visible(self, b: bool) -> None:
        self._visible = bool(b)
        self.text_item.setVisible(self._visible)
        self.leader_line.setVisible(self._visible)

    def setPickEffect(self, _active: bool) -> None:
        pass

    def set_color(self, color: Any) -> None:
        self._color = to_qcolor(color)
        self.text_item.setColor(self._color)
        self.leader_line.setPen(pg.mkPen(self._color, width=0.9))

    def hit_test(self, scene_pos: QtCore.QPointF) -> bool:
        if not self._visible or not self._text:
            return False
        local_pt = self.text_item.mapFromScene(scene_pos)
        return bool(self.text_item.boundingRect().contains(local_pt))
