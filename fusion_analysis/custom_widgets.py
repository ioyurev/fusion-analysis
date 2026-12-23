from __future__ import annotations

import importlib.resources
from typing import TYPE_CHECKING

from fusion_common import resolve_ui_icon
from PySide6 import QtCore, QtGui, QtSvg, QtWidgets

from fusion_analysis.measurement_data import (
    ThermalType,
    classify_segment_thermal_type,
    display_channel_name,
)
from fusion_analysis.onset_item import OnsetLine
from fusion_analysis.peak_items import Peak
from fusion_analysis.segment import (
    CurveSegment,
    SegmentDTA,
)
from fusion_analysis.segment_properties_window import (
    OnsetPropertiesWindow,
    SegmentPropertiesWindow,
)


def load_asset_icon(filename: str, size: int = 32) -> QtGui.QIcon:
    """Рендерит векторную SVG-иконку из assets/ с адаптацией currentColor к светлой и тёмной теме."""
    stem = filename.removesuffix(".png").removesuffix(".svg")
    svg_text = (
        importlib.resources.files("fusion_analysis")
        .joinpath(f"assets/{stem}.svg")
        .read_text(encoding="utf-8")
    )
    is_dark = (
        QtGui.QGuiApplication.styleHints().colorScheme() == QtCore.Qt.ColorScheme.Dark
    )
    fg_hex = "#F1F5F9" if is_dark else "#1E293B"
    themed_svg = svg_text.replace("currentColor", fg_hex)

    img = QtGui.QImage(size, size, QtGui.QImage.Format.Format_ARGB32)
    img.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(img)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    renderer = QtSvg.QSvgRenderer(QtCore.QByteArray(themed_svg.encode("utf-8")))
    renderer.render(painter, QtCore.QRectF(0, 0, size, size))
    painter.end()
    return QtGui.QIcon(QtGui.QPixmap.fromImage(img))


if TYPE_CHECKING:
    from fusion_analysis.plot_canvas import Selector
    from fusion_analysis.plotter import Plotter


def update_child_items_state(item: QtWidgets.QTreeWidgetItem) -> None:
    parent_state = item.checkState(0)
    for i in range(item.childCount()):
        child_item = item.child(i)
        if child_item is not None:
            child_item.setCheckState(0, parent_state)
            update_child_items_state(child_item)


def sync_segment_item_checkstate(seg_item: SegmentItem) -> None:
    """Синхронизирует тройной флажок SegmentItem по видимости всех дочерних кривых."""
    vis_states: list[bool] = []
    for i in range(seg_item.childCount()):
        child = seg_item.child(i)
        if child is not None:
            vis_states.append(child.checkState(0) == QtCore.Qt.CheckState.Checked)
    if not vis_states:
        state = (
            QtCore.Qt.CheckState.Checked
            if seg_item.artist.get_visible()
            else QtCore.Qt.CheckState.Unchecked
        )
    elif all(vis_states):
        state = QtCore.Qt.CheckState.Checked
    elif not any(vis_states):
        state = QtCore.Qt.CheckState.Unchecked
    else:
        state = QtCore.Qt.CheckState.PartiallyChecked
    seg_item.setCheckState(0, state)


class MySpinBox(QtWidgets.QDoubleSpinBox):
    selector: Selector | None = None

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.valueChanged.connect(self.handle_value_changed)

    def handle_value_changed(self, x: float) -> None:
        if self.selector is not None:
            self.selector.set_x(x=x, update_spinbox_value=False)

    def setValue(self, val: float, block_signal: bool = False) -> None:  # type: ignore[override]
        if block_signal:
            self.blockSignals(True)
            super().setValue(val)
            self.blockSignals(False)
        else:
            super().setValue(val)


class RemoveAction(QtGui.QAction):
    obj: CurveSegment | Peak | OnsetLine | None = None
    signal_about_to_remove = QtCore.Signal()
    signal_removed = QtCore.Signal()

    def __init__(self, parent: QtWidgets.QWidget) -> None:
        super().__init__(
            resolve_ui_icon(
                QtGui.QIcon.ThemeIcon.EditDelete,
                QtWidgets.QStyle.StandardPixmap.SP_TrashIcon,
            ),
            "Удалить",
            parent,
        )
        self.triggered.connect(self.remove_object)

    def remove_object(self) -> None:
        if self.obj is not None:
            self.signal_about_to_remove.emit()
            self.obj.remove(redraw=True)
            self.signal_removed.emit()


class EditAction(QtGui.QAction):
    obj: CurveSegment | Peak | OnsetLine | None = None
    signal_edit_requested = QtCore.Signal(object)

    def __init__(self, parent: QtWidgets.QWidget) -> None:
        super().__init__(
            resolve_ui_icon(
                QtGui.QIcon.ThemeIcon.DocumentProperties,
                QtWidgets.QStyle.StandardPixmap.SP_FileDialogContentsView,
            ),
            "Редактировать...",
            parent,
        )
        self.triggered.connect(self._on_triggered)

    def _on_triggered(self) -> None:
        if self.obj is not None:
            self.signal_edit_requested.emit(self.obj)


class PropertiesAction(QtGui.QAction):
    obj: CurveSegment | Peak | OnsetLine | None = None
    signal_about_to_apply = QtCore.Signal()
    signal_prop_applied = QtCore.Signal()
    signal_peak_props_requested = QtCore.Signal(object)

    def __init__(self, parent: QtWidgets.QWidget) -> None:
        super().__init__(
            resolve_ui_icon(
                QtGui.QIcon.ThemeIcon.DocumentProperties,
                QtWidgets.QStyle.StandardPixmap.SP_FileDialogDetailedView,
            ),
            "Свойства",
            parent,
        )
        self.triggered.connect(self.show_window)

    def show_window(self) -> None:
        match self.obj:
            case CurveSegment():
                w_seg = SegmentPropertiesWindow(self.obj)
                res_seg = w_seg.exec()
                if (
                    res_seg == QtWidgets.QDialog.DialogCode.Accepted
                    and w_seg.changes_are_made
                ):
                    self.signal_about_to_apply.emit()
                    self.obj.set_color(
                        (
                            w_seg.color.red() / 255.0,
                            w_seg.color.green() / 255.0,
                            w_seg.color.blue() / 255.0,
                        )
                    )
                    self.signal_prop_applied.emit()
            case Peak():
                self.signal_peak_props_requested.emit(self.obj)
            case OnsetLine():
                w_on = OnsetPropertiesWindow(onsetline=self.obj)
                res_on = w_on.exec()
                if (
                    res_on == QtWidgets.QDialog.DialogCode.Accepted
                    and w_on.changes_are_made
                ):
                    self.signal_about_to_apply.emit()
                    label = f"{self.obj.t}: " if self.obj.label_enabled else ""
                    label_time = (
                        f"{self.obj.info['Time']} {self.obj.units['Time']}"
                        if self.obj.label_time_enabled
                        else ""
                    )
                    if self.obj.label_temp_enabled:
                        t_val = round(self.obj.info[self.obj.temp_axis], 3)
                        t_unit = self.obj.units[self.obj.temp_axis]
                        label_temp = f"{t_val} {t_unit}"
                        if self.obj.label_time_enabled:
                            label_temp = f", {label_temp}"
                    else:
                        label_temp = ""
                    if self.obj.label_dta_enabled:
                        label_dta = f"{self.obj.info['DTA']} {self.obj.units['DTA']}"
                        if self.obj.label_temp_enabled or self.obj.label_time_enabled:
                            label_dta = f", {label_dta}"
                    else:
                        label_dta = ""
                    self.obj.ann.set_text(f"{label}{label_time}{label_temp}{label_dta}")
                    self.signal_prop_applied.emit()


class SegmentItem(QtWidgets.QTreeWidgetItem):
    artist: SegmentDTA

    def __init__(
        self,
        parent: QtWidgets.QTreeWidget,
        artist: SegmentDTA,
    ) -> None:
        super().__init__(parent)
        self.artist = artist
        self.refresh_icon()
        self.setCheckState(
            0,
            QtCore.Qt.CheckState.Checked
            if artist.get_visible()
            else QtCore.Qt.CheckState.Unchecked,
        )
        _, label_text = classify_segment_thermal_type(  # noqa: PU001
            artist.df[artist.temp_axis]
        )
        self.setText(0, f"Сегмент {artist.index}: {label_text}")

    def refresh_icon(self) -> None:
        if self.artist.thermal_type == ThermalType.HEAT:
            self.setIcon(0, load_asset_icon("icon_heat.svg"))
        elif self.artist.thermal_type == ThermalType.COOL:
            self.setIcon(0, load_asset_icon("icon_cool.svg"))
        elif self.artist.thermal_type == ThermalType.ISOTHERMAL:
            self.setIcon(0, load_asset_icon("icon_isothermal.svg"))


class CurveItem(QtWidgets.QTreeWidgetItem):
    artist: CurveSegment

    def __init__(self, parent: SegmentItem, curve: CurveSegment) -> None:
        super().__init__(parent)
        self.artist = curve
        self.refresh_icon()
        self.setText(0, display_channel_name(curve.channel_name))
        self.setCheckState(
            0,
            QtCore.Qt.CheckState.Checked
            if curve.get_visible()
            else QtCore.Qt.CheckState.Unchecked,
        )

    def refresh_icon(self) -> None:
        icon_name = "derivative.svg" if self.artist.is_derivative else "smooth.svg"
        self.setIcon(0, load_asset_icon(icon_name))


class PeakItem(QtWidgets.QTreeWidgetItem):
    artist: Peak

    def __init__(self, parent: CurveItem | SegmentItem, peak: Peak) -> None:
        super().__init__(parent)
        self.artist = peak
        self.refresh_icon()
        self.setText(0, f"Пик (Tp={peak.temp_peak:.1f})")
        self.setCheckState(
            0,
            QtCore.Qt.CheckState.Checked
            if peak.get_visible()
            else QtCore.Qt.CheckState.Unchecked,
        )

    def refresh_icon(self) -> None:
        self.setIcon(0, load_asset_icon("peak.svg"))


class OnsetItem(QtWidgets.QTreeWidgetItem):
    artist: OnsetLine

    def __init__(self, parent: PeakItem, onset_line: OnsetLine) -> None:
        super().__init__(parent)
        self.artist = onset_line
        self.refresh_icon()
        t_val = onset_line.info.get(onset_line.temp_axis, 0.0)
        self.setText(0, f"{onset_line.t}: {t_val:.1f}")
        self.setCheckState(
            0,
            QtCore.Qt.CheckState.Checked
            if onset_line.get_visible()
            else QtCore.Qt.CheckState.Unchecked,
        )

    def refresh_icon(self) -> None:
        self.setIcon(
            0,
            load_asset_icon("onset.svg" if self.artist.is_onset else "end.svg"),
        )


class TreeWidgetHandler(QtCore.QObject):
    list_segments: list[SegmentItem]
    curve_items: dict[tuple[int, str], CurveItem]
    has_massdata: bool

    def __init__(self, widget: QtWidgets.QTreeWidget, plotter: Plotter) -> None:
        super().__init__(parent=None)
        self.plotter = plotter
        self.widget = widget
        self.list_segments = []
        self.curve_items = {}
        self.has_massdata = False

    def select_curve_item(self, curve: CurveSegment) -> None:
        self.select_artist_item(curve)

    def select_artist_item(self, artist: object) -> None:
        self.widget.blockSignals(True)
        self.widget.clearSelection()
        it = QtWidgets.QTreeWidgetItemIterator(self.widget)
        while it.value() is not None:
            node = it.value()
            if (
                isinstance(node, (SegmentItem, CurveItem, PeakItem, OnsetItem))
                and node.artist is artist
            ):
                node.setSelected(True)
                self.widget.scrollToItem(node)
                break
            it += 1
        self.widget.blockSignals(False)

    def init(self, segments: list[SegmentDTA], has_massdata: bool) -> None:
        self.has_massdata = has_massdata
        self.list_segments = []
        self.curve_items = {}
        for segment in segments:
            seg_item = SegmentItem(self.widget, artist=segment)
            self.list_segments.append(seg_item)
            for ch_name, curve in segment.curves.items():
                c_item = CurveItem(seg_item, curve)
                self.curve_items[(segment.index, ch_name)] = c_item
                for peak in curve.peaks:
                    pk_item = PeakItem(c_item, peak)
                    for ol in peak.onset_lines:
                        OnsetItem(pk_item, ol)
                c_item.setExpanded(True)
            sync_segment_item_checkstate(seg_item)
            seg_item.setExpanded(True)

    def on_split(self) -> None:
        self.widget.blockSignals(True)
        self.widget.clear()
        self.init(segments=self.plotter.segments_dta, has_massdata=self.has_massdata)
        self.widget.blockSignals(False)


def ask_mass(parent: QtWidgets.QWidget | None = None) -> float | None:
    mass, ok = QtWidgets.QInputDialog.getDouble(  # noqa: PU001
        parent, "Введите массу", "Масса, мг:", 100.0, 0.01, 1e6, 1
    )
    return float(mass) if ok else None


def layoutSetEnabled(layout: QtWidgets.QLayout, enabled: bool) -> None:
    for i in range(layout.count()):
        item = layout.itemAt(i)
        if item is not None:
            widget = item.widget()
            if widget is not None:
                widget.setEnabled(enabled)
