from __future__ import annotations

import contextlib
import html
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import pyqtgraph as pg
from fusion_common import (
    AdditivePolynomialCalibration,
    CalibrationType,
    DirectPolynomialCalibration,
    IdentityCalibration,
    LookupSplineCalibration,
    PiecewisePolynomialSensorModel,
    PolynomialSensorModel,
)
from loguru import logger as log
from PySide6 import QtCore, QtGui, QtWidgets

if TYPE_CHECKING:
    from fusion_common import MeasurementRecord

CALIBRATION_TYPE_LABELS: dict[CalibrationType, str] = {
    CalibrationType.OFFSET: "Смещение (постоянная поправка)",
    CalibrationType.LINEAR: "Линейная",
    CalibrationType.QUADRATIC: "Квадратичная",
    CalibrationType.PIECEWISE: "Кусочно-линейная",
}


@dataclass(frozen=True)
class ExtrapolationInfo:
    """Результат проверки выхода температур записи за диапазон реперов."""

    has_extrapolation: bool
    warning: str


@dataclass(frozen=True)
class CalibrationStandardRow:
    """Строка таблицы реперной точки калибровки температуры."""

    name: str
    t_theor: float
    t_exp: float
    delta_t: float
    residual: float | None


@dataclass(frozen=True)
class TemperatureTractSummary:
    """Сводка параметров термопары, CJC и калибровки температурного канала."""

    sensor_short_name: str | None = None
    sensor_name: str | None = None
    sensor_description: str = ""
    sensor_emf_range: tuple[float, float] | None = None
    sensor_segments_count: int | None = None
    cjc_temp_c: float | None = None
    cjc_e_cold_mv: float | None = None
    cal_status: str = "Нет данных (импорт)"
    cal_type_key: str = ""
    cal_type_label: str = ""
    cal_description: str = ""
    cal_formula: str = ""
    cal_valid_range: tuple[float, float] | None = None
    cal_r_squared: float | None = None
    cal_sec: float | None = None
    cal_expanded_unc: float | None = None
    cal_max_abs_error: float | None = None
    cal_standards: tuple[CalibrationStandardRow, ...] = ()
    cal_curve_x: tuple[float, ...] = ()
    cal_curve_y: tuple[float, ...] = ()
    extrapolation_warning: str = ""
    has_extrapolation: bool = False


def _compute_extrapolation_info(
    cal_type_key: str,
    valid_range: tuple[float, float] | None,
    temp_values: np.ndarray | None,
) -> ExtrapolationInfo:
    if valid_range is None or temp_values is None or len(temp_values) == 0:
        return ExtrapolationInfo(has_extrapolation=False, warning="")
    finite = temp_values[np.isfinite(temp_values)]
    if len(finite) == 0:
        return ExtrapolationInfo(has_extrapolation=False, warning="")
    rng_lo, rng_hi = valid_range
    t_min = float(np.min(finite))
    t_max = float(np.max(finite))
    if t_min >= rng_lo and t_max <= rng_hi:
        return ExtrapolationInfo(has_extrapolation=False, warning="")
    span_s = f"{t_min:.1f}–{t_max:.1f} °C"
    rng_s = f"{rng_lo:.1f}–{rng_hi:.1f} °C"
    if cal_type_key == CalibrationType.PIECEWISE.value:
        return ExtrapolationInfo(
            has_extrapolation=True,
            warning=(
                f"Температуры опыта ({span_s}) выходят за диапазон реперов ({rng_s}); "
                "вне диапазона удерживается краевая поправка."
            ),
        )
    extra = (
        " Для квадратичной модели возможны заметные искажения."
        if cal_type_key == CalibrationType.QUADRATIC.value
        else ""
    )
    return ExtrapolationInfo(
        has_extrapolation=True,
        warning=(
            f"Экстраполяция: температуры опыта ({span_s}) выходят за диапазон реперов "
            f"({rng_s}).{extra}"
        ),
    )


def extract_temperature_tract_summary(
    record: MeasurementRecord | None,
    temp_values: np.ndarray | None = None,
) -> TemperatureTractSummary:
    """Извлекает read-only сводку термопары, CJC и калибровки из дескриптора температуры."""
    if record is None:
        return TemperatureTractSummary()

    desc = None
    for key in ("temperature", "temp_1", "Temp."):
        cand = record.get_descriptor(key)
        if cand is not None:
            desc = cand
            break
    if desc is None:
        return TemperatureTractSummary(cal_status="Нет температурного канала")

    sensor = desc.sensor
    s_short: str | None = None
    s_name: str | None = None
    s_desc = ""
    s_range: tuple[float, float] | None = None
    s_segs: int | None = None
    if sensor is not None:
        s_short = sensor.display_short_name
        s_name = sensor.name
        s_desc = sensor.description
        if isinstance(sensor, (PolynomialSensorModel, PiecewisePolynomialSensorModel)):
            s_range = (float(sensor.emf_min_mv), float(sensor.emf_max_mv))
        if isinstance(sensor, PiecewisePolynomialSensorModel):
            s_segs = len(sensor.segments)

    cjc_t = float(desc.cjc.temperature) if desc.cjc is not None else None
    cjc_e = float(desc.cjc.e_cold) if desc.cjc is not None else None

    cal = desc.calibration
    if cal is None:
        return TemperatureTractSummary(
            sensor_short_name=s_short,
            sensor_name=s_name,
            sensor_description=s_desc,
            sensor_emf_range=s_range,
            sensor_segments_count=s_segs,
            cjc_temp_c=cjc_t,
            cjc_e_cold_mv=cjc_e,
            cal_status="Не указана",
        )
    if isinstance(cal, IdentityCalibration):
        return TemperatureTractSummary(
            sensor_short_name=s_short,
            sensor_name=s_name,
            sensor_description=s_desc,
            sensor_emf_range=s_range,
            sensor_segments_count=s_segs,
            cjc_temp_c=cjc_t,
            cjc_e_cold_mv=cjc_e,
            cal_status="Выключена",
            cal_formula=cal.to_formula_str(),
        )
    if isinstance(cal, DirectPolynomialCalibration):
        return TemperatureTractSummary(
            sensor_short_name=s_short,
            sensor_name=s_name,
            sensor_description=s_desc,
            sensor_emf_range=s_range,
            sensor_segments_count=s_segs,
            cjc_temp_c=cjc_t,
            cjc_e_cold_mv=cjc_e,
            cal_status="Прямой полином (архив)",
            cal_formula=cal.to_formula_str(),
        )
    if isinstance(cal, LookupSplineCalibration):
        rng_l = (float(min(cal.t_exp_points)), float(max(cal.t_exp_points)))
        extrap = _compute_extrapolation_info("lookup", rng_l, temp_values)
        return TemperatureTractSummary(
            sensor_short_name=s_short,
            sensor_name=s_name,
            sensor_description=s_desc,
            sensor_emf_range=s_range,
            sensor_segments_count=s_segs,
            cjc_temp_c=cjc_t,
            cjc_e_cold_mv=cjc_e,
            cal_status="Таблично-сплайновая",
            cal_formula=cal.to_formula_str(),
            cal_valid_range=rng_l,
            extrapolation_warning=extrap.warning,
            has_extrapolation=extrap.has_extrapolation,
        )
    if isinstance(cal, AdditivePolynomialCalibration):
        t_key = cal.calibration_type.value
        t_lbl = CALIBRATION_TYPE_LABELS.get(cal.calibration_type, t_key)
        valid_rng = cal.valid_temp_range
        r_sq: float | None = None
        sec_v: float | None = None
        unc_v: float | None = None
        max_err: float | None = None
        residuals: list[float] = []
        try:
            st = cal.calculate_statistics()
            r_sq = st.r_squared
            sec_v = st.sec
            unc_v = st.expanded_uncertainty
            max_err = st.max_abs_error
            residuals = list(st.residuals)
        except ValueError as exc:
            log.bind(calibration=cal.name, error=str(exc)).warning(
                "Could not compute calibration statistics for display"
            )
        rows = tuple(
            CalibrationStandardRow(
                name=std.name,
                t_theor=float(std.t_theor),
                t_exp=float(std.t_exp),
                delta_t=float(std.t_theor - std.t_exp),
                residual=float(residuals[i]) if i < len(residuals) else None,
            )
            for i, std in enumerate(cal.standards)
        )
        curve_x: tuple[float, ...] = ()
        curve_y: tuple[float, ...] = ()
        if valid_rng is not None:
            r_lo, r_hi = valid_rng
            span = max(20.0, 0.1 * (r_hi - r_lo))
            xs = np.linspace(r_lo - span, r_hi + span, 160)
            ys = np.asarray(cal.apply(xs), dtype=float) - xs
            curve_x = tuple(float(v) for v in xs.tolist())
            curve_y = tuple(float(v) for v in ys.tolist())
        extrap = _compute_extrapolation_info(t_key, valid_rng, temp_values)
        status_label = cal.name.strip() or t_lbl
        return TemperatureTractSummary(
            sensor_short_name=s_short,
            sensor_name=s_name,
            sensor_description=s_desc,
            sensor_emf_range=s_range,
            sensor_segments_count=s_segs,
            cjc_temp_c=cjc_t,
            cjc_e_cold_mv=cjc_e,
            cal_status=status_label,
            cal_type_key=t_key,
            cal_type_label=t_lbl,
            cal_description=cal.description,
            cal_formula=cal.to_formula_str(),
            cal_valid_range=valid_rng,
            cal_r_squared=r_sq,
            cal_sec=sec_v,
            cal_expanded_unc=unc_v,
            cal_max_abs_error=max_err,
            cal_standards=rows,
            cal_curve_x=curve_x,
            cal_curve_y=curve_y,
            extrapolation_warning=extrap.warning,
            has_extrapolation=extrap.has_extrapolation,
        )
    return TemperatureTractSummary()


def is_temp_outside_calibration(
    summary: TemperatureTractSummary | None,
    temp_c: float | None,
) -> bool:
    """Проверяет, выходит ли температура точки за диапазон калибровочных реперов."""
    if summary is None or temp_c is None or summary.cal_valid_range is None:
        return False
    rng_lo, rng_hi = summary.cal_valid_range
    return temp_c < rng_lo or temp_c > rng_hi


def format_tract_compact_rows(
    summary: TemperatureTractSummary,
) -> list[tuple[str, str]]:
    """Формирует компактные пары (подпись, значение) для паспорта и сводной панели."""
    rows: list[tuple[str, str]] = []
    if summary.sensor_short_name:
        rows.append(("Термопара", summary.sensor_short_name))
    if summary.cjc_temp_c is not None:
        e_part = (
            f" ({summary.cjc_e_cold_mv:.3f} мВ)"
            if summary.cjc_e_cold_mv is not None
            else ""
        )
        rows.append(("Холодный спай", f"{summary.cjc_temp_c:.1f} °C{e_part}"))
    rows.append(("Калибровка", summary.cal_status))
    if summary.cal_valid_range is not None:
        lo, hi = summary.cal_valid_range
        rows.append(("Реперы T", f"{lo:.1f}–{hi:.1f} °C"))
    if summary.cal_r_squared is not None or summary.cal_expanded_unc is not None:
        parts: list[str] = []
        if summary.cal_r_squared is not None:
            parts.append(f"R²={summary.cal_r_squared:.4f}")
        if summary.cal_expanded_unc is not None:
            parts.append(f"U=±{summary.cal_expanded_unc:.2f} °C")
        rows.append(("Качество", " | ".join(parts)))
    return rows


def format_tract_html_suffix(summary: TemperatureTractSummary) -> str:
    """Форматирует HTML-строки температурного тракта для карточки паспорта."""
    lines = [
        f'<span style="color:#64748B;">{html.escape(k)}:</span> <b>{html.escape(v)}</b>'
        for k, v in format_tract_compact_rows(summary)
    ]
    if summary.extrapolation_warning:
        lines.append(
            '<span style="color:#B45309;"><b>'
            f"{html.escape(summary.extrapolation_warning)}</b></span>"
        )
    return "<br>".join(lines)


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
