from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

if TYPE_CHECKING:
    from fusion_analysis.calibration_info import TemperatureTractSummary


class TemperatureTractDialog(QtWidgets.QDialog):
    """Немодальное окно просмотра термопары, холодного спая и деталей калибровки."""

    def __init__(
        self,
        summary: TemperatureTractSummary,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setModal(False)
        self.setWindowTitle("Термопара и калибровка")
        self.resize(760, 560)
        self._curve_color = "#0284C7"

        root = QtWidgets.QVBoxLayout(self)
        self.lbl_extrap_warn = QtWidgets.QLabel("")
        self.lbl_extrap_warn.setWordWrap(True)
        self.lbl_extrap_warn.setStyleSheet(
            "color: #9A3412; background-color: #FFEDD5; "
            "border: 1px solid #FDBA74; border-radius: 4px; "
            "padding: 6px; font-weight: bold;"
        )
        self.lbl_extrap_warn.hide()
        root.addWidget(self.lbl_extrap_warn)

        sensor_gb = QtWidgets.QGroupBox("Термопара и холодный спай (CJC)")
        self.sensor_form = QtWidgets.QFormLayout(sensor_gb)
        root.addWidget(sensor_gb)

        cal_gb = QtWidgets.QGroupBox("Калибровка температуры")
        cal_layout = QtWidgets.QVBoxLayout(cal_gb)
        self.cal_form = QtWidgets.QFormLayout()
        cal_layout.addLayout(self.cal_form)

        self.table_standards = QtWidgets.QTableWidget(0, 5)
        self.table_standards.setHorizontalHeaderLabels(
            ["Стандарт", "T теор, °C", "T эксп, °C", "ΔT, °C", "Остаток, °C"]
        )
        self.table_standards.horizontalHeader().setStretchLastSection(True)
        self.table_standards.setEditTriggers(
            QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.table_standards.setMaximumHeight(160)
        cal_layout.addWidget(self.table_standards)

        plots_row = QtWidgets.QHBoxLayout()
        self.plot_curve = pg.PlotWidget(title="Поправка ΔT = Tтеор − Tэксп")
        self.plot_curve.showGrid(x=True, y=True, alpha=0.3)
        self.plot_curve.setLabel("bottom", "T эксп, °C")
        self.plot_curve.setLabel("left", "ΔT, °C")
        self.plot_resid = pg.PlotWidget(title="Остатки калибровки")
        self.plot_resid.showGrid(x=True, y=True, alpha=0.3)
        self.plot_resid.setLabel("bottom", "T эксп, °C")
        self.plot_resid.setLabel("left", "Остаток, °C")
        plots_row.addWidget(self.plot_curve, 1)
        plots_row.addWidget(self.plot_resid, 1)
        cal_layout.addLayout(plots_row, 1)
        root.addWidget(cal_gb, 1)

        style_hints = QtGui.QGuiApplication.styleHints()
        style_hints.colorSchemeChanged.connect(self._apply_theme)
        self._apply_theme(style_hints.colorScheme())
        self.set_summary(summary)

    def _apply_theme(self, scheme: QtCore.Qt.ColorScheme) -> None:
        is_dark = scheme == QtCore.Qt.ColorScheme.Dark
        bg_hex = "#0F172A" if is_dark else "#FFFFFF"
        fg_hex = "#CBD5E1" if is_dark else "#1E293B"
        self._curve_color = "#38BDF8" if is_dark else "#0284C7"
        for pw in (self.plot_curve, self.plot_resid):
            with contextlib.suppress(RuntimeError):
                pw.setBackground(bg_hex)
                p_item = pw.getPlotItem()
                if p_item is not None:
                    for ax_name in ("bottom", "left"):
                        ax = p_item.getAxis(ax_name)
                        ax.setPen(fg_hex)
                        ax.setTextPen(fg_hex)

    def _fill_form(
        self, form: QtWidgets.QFormLayout, rows: list[tuple[str, str]]
    ) -> None:
        while form.rowCount():
            form.removeRow(0)
        for key, value in rows:
            lbl = QtWidgets.QLabel(value)
            lbl.setWordWrap(True)
            lbl.setTextInteractionFlags(
                QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
            )
            form.addRow(key, lbl)

    def set_summary(self, summary: TemperatureTractSummary) -> None:
        if summary.extrapolation_warning:
            self.lbl_extrap_warn.setText(summary.extrapolation_warning)
            self.lbl_extrap_warn.show()
        else:
            self.lbl_extrap_warn.hide()

        sensor_rows: list[tuple[str, str]] = [
            ("Профиль:", summary.sensor_name or "Не указан"),
        ]
        if summary.sensor_description:
            sensor_rows.append(("Описание:", summary.sensor_description))
        if summary.sensor_emf_range is not None:
            e_lo, e_hi = summary.sensor_emf_range
            sensor_rows.append(("Диапазон ЭДС:", f"{e_lo:.3f}–{e_hi:.3f} мВ"))
        if summary.sensor_segments_count is not None:
            sensor_rows.append(
                ("Поддиапазоны ГОСТ:", str(summary.sensor_segments_count))
            )
        if summary.cjc_temp_c is not None:
            cjc_e_s = (
                f" ({summary.cjc_e_cold_mv:.3f} мВ)"
                if summary.cjc_e_cold_mv is not None
                else ""
            )
            sensor_rows.append(
                ("Холодный спай:", f"{summary.cjc_temp_c:.2f} °C{cjc_e_s}")
            )
        else:
            sensor_rows.append(("Холодный спай:", "Нет данных"))
        self._fill_form(self.sensor_form, sensor_rows)

        cal_rows: list[tuple[str, str]] = [("Статус:", summary.cal_status)]
        if summary.cal_type_label:
            cal_rows.append(("Тип:", summary.cal_type_label))
        if summary.cal_description:
            cal_rows.append(("Описание:", summary.cal_description))
        if summary.cal_formula:
            cal_rows.append(("Формула:", summary.cal_formula))
        if summary.cal_valid_range is not None:
            lo, hi = summary.cal_valid_range
            cal_rows.append(("Диапазон реперов:", f"{lo:.1f}–{hi:.1f} °C"))
        stats_parts: list[str] = []
        if summary.cal_r_squared is not None:
            stats_parts.append(f"R² = {summary.cal_r_squared:.4f}")
        if summary.cal_sec is not None:
            stats_parts.append(f"SEC = {summary.cal_sec:.3f} °C")
        if summary.cal_expanded_unc is not None:
            stats_parts.append(f"U(k=2) = ±{summary.cal_expanded_unc:.3f} °C")
        if summary.cal_max_abs_error is not None:
            stats_parts.append(f"Макс. ошибка = {summary.cal_max_abs_error:.3f} °C")
        if stats_parts:
            cal_rows.append(("Статистика:", " | ".join(stats_parts)))
        self._fill_form(self.cal_form, cal_rows)

        has_stds = bool(summary.cal_standards)
        self.table_standards.setVisible(has_stds)
        self.plot_curve.setVisible(has_stds)
        self.plot_resid.setVisible(has_stds)
        self.plot_curve.clear()
        self.plot_resid.clear()
        self.table_standards.setRowCount(len(summary.cal_standards))
        if has_stds:
            for r_i, row in enumerate(summary.cal_standards):
                res_s = f"{row.residual:+.3f}" if row.residual is not None else "—"
                vals = (
                    row.name,
                    f"{row.t_theor:.2f}",
                    f"{row.t_exp:.2f}",
                    f"{row.delta_t:+.2f}",
                    res_s,
                )
                for c_i, text in enumerate(vals):
                    item = QtWidgets.QTableWidgetItem(text)
                    if c_i > 0:
                        item.setTextAlignment(
                            QtCore.Qt.AlignmentFlag.AlignRight
                            | QtCore.Qt.AlignmentFlag.AlignVCenter
                        )
                    self.table_standards.setItem(r_i, c_i, item)
            self.table_standards.resizeColumnsToContents()

            t_exps = np.array([r.t_exp for r in summary.cal_standards], dtype=float)
            d_ts = np.array([r.delta_t for r in summary.cal_standards], dtype=float)
            if summary.cal_curve_x and summary.cal_curve_y:
                self.plot_curve.plot(
                    np.array(summary.cal_curve_x, dtype=float),
                    np.array(summary.cal_curve_y, dtype=float),
                    pen=pg.mkPen(self._curve_color, width=2),
                )
            self.plot_curve.plot(
                t_exps, d_ts, pen=None, symbol="o", symbolBrush="#EF4444"
            )
            self.plot_resid.addItem(
                pg.InfiniteLine(
                    pos=0.0,
                    angle=0,
                    pen=pg.mkPen("#94A3B8", width=1, style=QtCore.Qt.PenStyle.DashLine),
                )
            )
            res_pts = [
                (r.t_exp, r.residual)
                for r in summary.cal_standards
                if r.residual is not None
            ]
            if res_pts:
                self.plot_resid.plot(
                    np.array([p_x for p_x, _ in res_pts], dtype=float),
                    np.array([p_y for _, p_y in res_pts], dtype=float),
                    pen=None,
                    symbol="o",
                    symbolBrush="#16A34A",
                )
