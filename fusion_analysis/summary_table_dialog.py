from __future__ import annotations

from typing import TYPE_CHECKING

from fusion_common import resolve_ui_icon
from PySide6 import QtCore, QtGui, QtWidgets

from fusion_analysis.measurement_data import display_channel_name
from fusion_analysis.segment_properties_window import _copy_with_feedback

if TYPE_CHECKING:
    from fusion_analysis.segment import SegmentDTA

SUMMARY_TABLE_HEADERS: tuple[str, ...] = (
    "Сегмент",
    "T_init",
    "T_onset",
    "T_peak",
    "T(tp - τ)",
    "T_end",
    "T_ret",
    "T_50%",
    "Площадь",
    "Высота Hp",
    "FWHM",
    "ΔY / Δm",
)


def build_peaks_summary_rows(
    segments_dta: list[SegmentDTA],
) -> list[tuple[str, ...]]:
    """Формирует строки сводной таблицы всех выделенных пиков по всем кривым сегментов."""
    rows: list[tuple[str, ...]] = []
    for seg in segments_dta:
        for curve in seg.curves.values():
            for pk in curve.peaks:
                onset_vals = [
                    ol.info.get(ol.temp_axis, 0.0)
                    for ol in pk.onset_lines
                    if ol.is_onset
                ]
                end_vals = [
                    ol.info.get(ol.temp_axis, 0.0)
                    for ol in pk.onset_lines
                    if not ol.is_onset
                ]
                t_on_s = f"{onset_vals[0]:.2f}" if onset_vals else "—"  # noqa: MI001
                t_end_s = f"{end_vals[0]:.2f}" if end_vals else "—"  # noqa: MI001
                mm = pk.melting_metrics
                dm_part = (
                    f"{pk.delta_y:+.3f} ({pk.delta_mass_mg:+.3f} мг)"
                    if pk.delta_mass_mg is not None
                    else f"{pk.delta_y:+.3f}"
                )
                rows.append(
                    (
                        f"Сегмент {seg.index} ({display_channel_name(curve.channel_name)})",
                        f"{mm.t_init_dev:.2f}",
                        t_on_s,
                        f"{pk.temp_peak:.2f}",
                        f"{mm.temp_lag_corrected:.2f}",
                        t_end_s,
                        f"{mm.t_return_dev:.2f}",
                        f"{pk.temp_half:.2f}",
                        str(pk.area).replace(" / ", "/"),
                        f"{pk.peak_height:.4f}",
                        f"{pk.fwhm_temp:.2f}",
                        dm_part,
                    )
                )
    return rows


def _leading_float(text: str) -> float | None:
    token = text.strip().split(" ", 1)[0].replace(",", ".")  # noqa: MI001, PU001
    try:
        return float(token)
    except ValueError:
        return None


class _NumericAwareItem(QtWidgets.QTableWidgetItem):
    """Элемент таблицы с числовой сортировкой при наличии ведущего числа."""

    def __lt__(self, other: QtWidgets.QTableWidgetItem) -> bool:
        a = _leading_float(self.text())
        b = _leading_float(other.text())
        if a is not None and b is not None:
            return a < b
        return super().__lt__(other)


class SummaryTableDialog(QtWidgets.QDialog):
    """Окно сводной таблицы всех пиков и фазовых переходов измерения с экспортом в TSV."""

    def __init__(
        self,
        segments_dta: list[SegmentDTA],
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Сводная таблица пиков и фазовых переходов")
        self.resize(960, 360)
        self.rows = build_peaks_summary_rows(segments_dta)

        layout = QtWidgets.QVBoxLayout(self)
        self.table = QtWidgets.QTableWidget(len(self.rows), len(SUMMARY_TABLE_HEADERS))
        self.table.setHorizontalHeaderLabels(list(SUMMARY_TABLE_HEADERS))
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setStretchLastSection(True)
        for r_idx, row_vals in enumerate(self.rows):
            for c_idx, cell_text in enumerate(row_vals):
                item = _NumericAwareItem(cell_text)
                item.setFlags(item.flags() & ~QtGui.Qt.ItemFlag.ItemIsEditable)
                if c_idx > 0:
                    item.setTextAlignment(
                        QtCore.Qt.AlignmentFlag.AlignRight
                        | QtCore.Qt.AlignmentFlag.AlignVCenter
                    )
                self.table.setItem(r_idx, c_idx, item)
        self.table.setSortingEnabled(True)
        self.table.resizeColumnsToContents()
        layout.addWidget(self.table, 1)

        btn_row = QtWidgets.QHBoxLayout()
        copy_label = "Копировать таблицу (TSV для Excel)"
        self.btn_copy = QtWidgets.QPushButton(
            resolve_ui_icon(
                QtGui.QIcon.ThemeIcon.EditCopy,
                QtWidgets.QStyle.StandardPixmap.SP_FileDialogDetailedView,
            ),
            copy_label,
        )
        btn_close = QtWidgets.QPushButton(
            resolve_ui_icon(
                QtGui.QIcon.ThemeIcon.WindowClose,
                QtWidgets.QStyle.StandardPixmap.SP_DialogCloseButton,
            ),
            "Закрыть",
        )
        self.btn_copy.clicked.connect(lambda: self._copy_tsv(copy_label))
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_copy)
        btn_row.addStretch()
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)

    def _copy_tsv(self, copy_label: str) -> None:
        lines = ["\t".join(SUMMARY_TABLE_HEADERS)]
        for r_idx in range(self.table.rowCount()):
            row_cells: list[str] = []
            for c_idx in range(self.table.columnCount()):
                cell = self.table.item(r_idx, c_idx)
                row_cells.append(cell.text() if cell is not None else "")
            lines.append("\t".join(row_cells))
        _copy_with_feedback(self.btn_copy, "\n".join(lines), copy_label)
