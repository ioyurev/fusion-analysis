from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

import numpy as np
import pyqtgraph as pg
from fusion_common import resolve_ui_icon
from PySide6 import QtCore, QtGui, QtWidgets

from fusion_analysis.helpers import configure_dialog_buttons, fraser_suzuki_curve
from fusion_analysis.measurement_data import display_channel_name


def _copy_with_feedback(
    btn: QtWidgets.QPushButton,
    text: str,
    default_label: str,
    reset_ms: int = 1500,
) -> None:
    QtGui.QGuiApplication.clipboard().setText(text)
    btn.setText("Скопировано")

    def _restore() -> None:
        with contextlib.suppress(RuntimeError):
            btn.setText(default_label)

    QtCore.QTimer.singleShot(reset_ms, _restore)


if TYPE_CHECKING:
    from fusion_analysis.peak_items import OnsetLine, Peak
    from fusion_analysis.segment import CurveSegment, SegmentDTA


def color_to_qcolor(c: Any) -> QtGui.QColor:
    if isinstance(c, QtGui.QColor):
        return c
    if isinstance(c, (tuple, list)) and len(c) >= 3:
        r_f, g_f, b_f, *_ = c
        if max(float(r_f), float(g_f), float(b_f)) <= 1.0:
            return QtGui.QColor(
                int(255 * float(r_f)),
                int(255 * float(g_f)),
                int(255 * float(b_f)),
            )
        return QtGui.QColor(int(r_f), int(g_f), int(b_f))
    return QtGui.QColor(str(c))


class SegmentPropertiesWindow(QtWidgets.QDialog):
    def __init__(
        self,
        segment: CurveSegment,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._base_title = "Свойства сегмента"
        self.setWindowTitle(self._base_title)
        self.setWindowFlag(QtCore.Qt.WindowType.WindowCloseButtonHint, False)
        self.setMinimumWidth(260)
        self.changes_are_made = False
        self.color = color_to_qcolor(segment.get_color())

        grid = QtWidgets.QGridLayout(self)
        grid.addWidget(QtWidgets.QLabel("Цвет:"), 0, 0)
        self.w_color = QtWidgets.QWidget()
        self.w_color.setMinimumSize(24, 24)
        self.w_color.setStyleSheet(f"background-color: {self.color.name()};")
        self.btn_color = QtWidgets.QPushButton("Изменить")
        self.btn_color.clicked.connect(self.change_color)
        grid.addWidget(self.w_color, 0, 1)
        grid.addWidget(self.btn_color, 0, 2)
        grid.setColumnStretch(3, 1)

        btns = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        configure_dialog_buttons(btns, "Сохранить", "Отмена")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        grid.addWidget(btns, 1, 0, 1, 4)

    def change_color(self) -> None:
        dlg = QtWidgets.QColorDialog(self)
        dlg.setCurrentColor(self.color)
        color = dlg.getColor()
        if color.isValid():
            self.changes_are_made = True
            self.setWindowTitle(f"{self._base_title} *")
            self.color = color
            self.w_color.setStyleSheet(f"background-color: {self.color.name()};")


class ConversionCurveWidget(QtWidgets.QWidget):
    """Встраиваемый график степени превращения α(T, t) и профиля Фрейзера-Сузуки."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.lbl_coords = QtWidgets.QLabel("Курсор: —")
        self.lbl_coords.setStyleSheet("font-family: Consolas, monospace;")
        outer.addWidget(self.lbl_coords)
        row = QtWidgets.QHBoxLayout()
        outer.addLayout(row, 1)

        self.plot_alpha = pg.PlotWidget(title="α(t)")
        self.plot_alpha.showGrid(x=True, y=True, alpha=0.3)
        self.plot_alpha.setLabel("bottom", "Время, мин")
        self.plot_alpha.setLabel("left", "Степень превращения α, %")
        self.plot_rate = pg.PlotWidget(title="dα/dt и профиль Фрейзера-Сузуки")
        self.plot_rate.showGrid(x=True, y=True, alpha=0.3)
        self.plot_rate.setLabel("left", "Скорость dα/dt, мин⁻¹")
        self.legend_rate = self.plot_rate.addLegend()
        row.addWidget(self.plot_alpha, 1)
        row.addWidget(self.plot_rate, 1)

        self._temp_label = "Температура"
        self.plot_alpha.scene().sigMouseMoved.connect(self._on_move_alpha)
        self.plot_rate.scene().sigMouseMoved.connect(self._on_move_rate)
        style_hints = QtGui.QGuiApplication.styleHints()
        style_hints.colorSchemeChanged.connect(self._apply_theme)
        self._apply_theme(style_hints.colorScheme())

    def _apply_theme(self, scheme: QtCore.Qt.ColorScheme) -> None:
        is_dark = scheme == QtCore.Qt.ColorScheme.Dark
        bg_hex = "#0F172A" if is_dark else "#FFFFFF"
        fg_hex = "#CBD5E1" if is_dark else "#1E293B"
        for pw in (self.plot_alpha, self.plot_rate):
            with contextlib.suppress(RuntimeError):
                pw.setBackground(bg_hex)
                p_item = pw.getPlotItem()
                if p_item is not None:
                    for ax_name in ("bottom", "left"):
                        ax = p_item.getAxis(ax_name)
                        ax.setPen(fg_hex)
                        ax.setTextPen(fg_hex)

    def set_peak(self, peak: Peak) -> None:
        self.plot_alpha.clear()
        self.plot_rate.clear()
        self.legend_rate.clear()
        self._temp_label = display_channel_name(peak.temp_axis)
        self.plot_rate.setLabel("bottom", self._temp_label)
        self.plot_rate.setTitle(
            f"dα/dt и профиль Фрейзера-Сузуки (T₅₀%={peak.temp_half:.1f})"
        )
        alpha_pct = np.asarray(peak.conversion_alpha, dtype=float) * 100.0
        self.plot_alpha.plot(
            np.asarray(peak.df["Time"], dtype=float),
            alpha_pct,
            pen=pg.mkPen("#0D9AFD", width=2),
        )
        self.plot_alpha.addItem(
            pg.InfiniteLine(
                pos=50.0,
                angle=0,
                pen=pg.mkPen("#94A3B8", width=1, style=QtCore.Qt.PenStyle.DashLine),
            )
        )
        is_dark = (
            QtGui.QGuiApplication.styleHints().colorScheme()
            == QtCore.Qt.ColorScheme.Dark
        )
        fg_hex = "#CBD5E1" if is_dark else "#1E293B"
        t_vals = np.asarray(peak.df[peak.temp_axis], dtype=float)
        rate_vals = np.asarray(peak.conversion_rate, dtype=float)
        self.plot_rate.plot(
            t_vals,
            rate_vals,
            pen=pg.mkPen("#FD700D", width=2),
            name="dα/dt (эксп.)",
        )
        if len(rate_vals) > 0 and peak.fwhm_temp > 1e-6:
            fs_fit = fraser_suzuki_curve(
                t_vals,
                height=float(np.max(rate_vals)),
                center=peak.temp_peak,
                fwhm=peak.fwhm_temp,
                asymmetry=peak.asymmetry_a3,
            )
            self.plot_rate.plot(
                t_vals,
                fs_fit,
                pen=pg.mkPen(fg_hex, width=1.6, style=QtCore.Qt.PenStyle.DashLine),
                name=f"Fraser-Suzuki (a3={peak.asymmetry_a3:.2f})",
            )

    def _on_move_alpha(self, pos: QtCore.QPointF) -> None:
        p_item = self.plot_alpha.getPlotItem()
        if p_item and p_item.vb.sceneBoundingRect().contains(pos):
            pt = p_item.vb.mapSceneToView(pos)
            self.lbl_coords.setText(f"α(t): t = {pt.x():.3f} мин | α = {pt.y():.2f} %")

    def _on_move_rate(self, pos: QtCore.QPointF) -> None:
        p_item = self.plot_rate.getPlotItem()
        if p_item and p_item.vb.sceneBoundingRect().contains(pos):
            pt = p_item.vb.mapSceneToView(pos)
            self.lbl_coords.setText(
                f"dα/dt: {self._temp_label} = {pt.x():.2f} | dα/dt = {pt.y():.4f} мин⁻¹"
            )


class PeakPropertiesWindow(QtWidgets.QDialog):
    """Немодальный инспектор свойств пика с вкладками метрик и α(T, t)."""

    before_peak_change = QtCore.Signal()
    peak_changed = QtCore.Signal()

    def __init__(
        self,
        peak: Peak,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setModal(False)
        self.setWindowTitle("Свойства пика / интервала")
        self.resize(620, 460)
        self.peak: Peak = peak
        self._plain_metrics_text: str = ""

        root = QtWidgets.QVBoxLayout(self)
        self.tabs = QtWidgets.QTabWidget()
        root.addWidget(self.tabs, 1)

        metrics_page = QtWidgets.QWidget()
        m_layout = QtWidgets.QVBoxLayout(metrics_page)
        self.metrics_container = QtWidgets.QWidget()
        self.metrics_vbox = QtWidgets.QVBoxLayout(self.metrics_container)
        self.metrics_vbox.setContentsMargins(0, 0, 0, 0)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setWidget(self.metrics_container)
        m_layout.addWidget(scroll, 1)

        self.checkbox_label = QtWidgets.QCheckBox("Отображать подпись на графике")
        self.checkbox_delta_mode = QtWidgets.QCheckBox(
            "Показывать перепад ΔY вместо площади (для ступеней ТГА)"
        )
        self.checkbox_label.stateChanged.connect(self._on_option_toggled)
        self.checkbox_delta_mode.stateChanged.connect(self._on_option_toggled)
        m_layout.addWidget(self.checkbox_label)
        m_layout.addWidget(self.checkbox_delta_mode)

        copy_label = "Копировать метрики"
        self.btn_copy_metrics = QtWidgets.QPushButton(
            resolve_ui_icon(
                QtGui.QIcon.ThemeIcon.EditCopy,
                QtWidgets.QStyle.StandardPixmap.SP_FileDialogDetailedView,
            ),
            copy_label,
        )
        self.btn_copy_metrics.clicked.connect(
            lambda: _copy_with_feedback(
                self.btn_copy_metrics, self._plain_metrics_text, copy_label
            )
        )
        m_layout.addWidget(self.btn_copy_metrics)
        self.tabs.addTab(metrics_page, "Метрики")

        self.conversion_widget = ConversionCurveWidget(self)
        self.tabs.addTab(self.conversion_widget, "Степень превращения α(T, t)")
        self.set_peak(peak)

    def _add_group(self, title: str, rows: list[tuple[str, str]]) -> list[str]:
        gb = QtWidgets.QGroupBox(title)
        form = QtWidgets.QFormLayout(gb)
        lines = [f"[{title}]"]
        for key, value in rows:
            lbl_val = QtWidgets.QLabel(value)
            lbl_val.setTextInteractionFlags(
                QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
            )
            form.addRow(key, lbl_val)
            lines.append(f"{key} {value}")
        self.metrics_vbox.addWidget(gb)
        return lines

    def set_peak(self, peak: Peak) -> None:
        self.peak = peak
        while self.metrics_vbox.count():
            item = self.metrics_vbox.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.deleteLater()

        tg = peak.tg_metrics
        mm = peak.melting_metrics
        dm_str = (
            f" ({peak.delta_mass_mg:+.3f} мг)" if peak.delta_mass_mg is not None else ""
        )
        text_lines: list[str] = []
        text_lines.extend(
            self._add_group(
                "Основные характеристики",
                [
                    ("Площадь:", str(peak.area)),
                    (
                        "Вершина пика (Tp):",
                        f"{peak.temp_peak:.2f} (tp: {peak.t_peak:.3f} мин)",
                    ),
                    ("Точка 50% превращения:", f"{peak.temp_half:.2f}"),
                    (
                        "Высота / FWHM:",
                        f"{peak.peak_height:.4f} / {peak.fwhm_temp:.2f}",
                    ),
                    ("Асимметрия a₃:", f"{peak.asymmetry_a3:+.3f}"),
                    ("Перепад ΔY:", f"{peak.delta_y:+.4f}{dm_str}"),
                ],
            )
        )
        text_lines.extend(
            self._add_group(
                "Интервал плавления и релаксация",
                [
                    ("Начало отклонения T_init:", f"{mm.t_init_dev:.2f}"),
                    ("Возврат T_ret:", f"{mm.t_return_dev:.2f}"),
                    ("Релаксация спада τ:", f"{mm.tau_relax_sec:.2f} с"),
                    ("Оценка T(tp - τ):", f"{mm.temp_lag_corrected:.2f}"),
                ],
            )
        )
        text_lines.extend(
            self._add_group(
                "Ступень стеклования",
                [
                    ("Средняя точка Tg:", f"{tg.tg_mid:.2f}"),
                    ("Точка перегиба:", f"{tg.t_inflection:.2f}"),
                    ("Фиктивная температура Tf:", f"{tg.t_fictive:.2f}"),
                    ("Скачок ΔY:", f"{tg.delta_y_step:+.4f}"),
                ],
            )
        )
        if (
            peak.sync_mass_change_pct is not None
            and peak.sync_mass_start_pct is not None
        ):
            sync_mg_s = (
                f" ({peak.sync_mass_change_mg:+.3f} мг)"
                if peak.sync_mass_change_mg is not None
                else ""
            )
            eff_s = (
                str(peak.effect_per_reacted_mass)
                if peak.effect_per_reacted_mass is not None
                else "переход без существенного изменения массы"
            )
            text_lines.extend(
                self._add_group(
                    "Синхронный анализ ТГА-ДТА",
                    [
                        ("Масса к началу пика:", f"{peak.sync_mass_start_pct:.2f} %"),
                        (
                            "Δm под пиком:",
                            f"{peak.sync_mass_change_pct:+.3f} %{sync_mg_s}",
                        ),
                        ("Удельный эффект:", eff_s),
                    ],
                )
            )
        self.metrics_vbox.addStretch(1)
        self._plain_metrics_text = "\n".join(text_lines)

        self.checkbox_label.blockSignals(True)
        self.checkbox_delta_mode.blockSignals(True)
        self.checkbox_label.setChecked(peak.label_enabled)
        self.checkbox_delta_mode.setChecked(peak.show_delta_y_in_label)
        self.checkbox_label.blockSignals(False)
        self.checkbox_delta_mode.blockSignals(False)
        self.conversion_widget.set_peak(peak)

    def _on_option_toggled(self) -> None:
        self.before_peak_change.emit()
        self.peak.label_enabled = self.checkbox_label.isChecked()
        self.peak.show_delta_y_in_label = self.checkbox_delta_mode.isChecked()
        if self.peak.ann is not None:
            self.peak.ann.set_text(self.peak.format_label_text())
        self.peak_changed.emit()


class OnsetPropertiesWindow(QtWidgets.QDialog):
    def __init__(
        self,
        onsetline: OnsetLine,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        self.onsetline = onsetline
        super().__init__(parent)
        self.setWindowFlag(QtCore.Qt.WindowType.WindowCloseButtonHint, False)
        self.setMinimumWidth(260)
        self.changes_are_made = False
        self._base_title = (
            "Свойства начала пика" if self.onsetline.is_onset else "Свойства конца пика"
        )
        self.setWindowTitle(self._base_title)

        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(QtWidgets.QLabel("<b>Отображение информации</b>"))
        self.checkbox_label = QtWidgets.QCheckBox("Подпись")
        self.checkbox_time = QtWidgets.QCheckBox("Время")
        self.checkbox_temp = QtWidgets.QCheckBox("Температура")
        self.checkbox_dta = QtWidgets.QCheckBox("ДТА")

        self.checkbox_label.setChecked(self.onsetline.label_enabled)
        self.checkbox_time.setChecked(self.onsetline.label_time_enabled)
        self.checkbox_temp.setChecked(self.onsetline.label_temp_enabled)
        self.checkbox_dta.setChecked(self.onsetline.label_dta_enabled)

        for cb in (
            self.checkbox_label,
            self.checkbox_time,
            self.checkbox_temp,
            self.checkbox_dta,
        ):
            cb.stateChanged.connect(self.change_label)
            layout.addWidget(cb)
        layout.addStretch()

        btns = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        configure_dialog_buttons(btns, "Сохранить", "Отмена")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def change_label(self) -> None:
        if not self.changes_are_made:
            self.changes_are_made = True
            self.setWindowTitle(f"{self._base_title} *")

    def exec(self) -> int:
        result = super().exec()
        if result == QtWidgets.QDialog.DialogCode.Accepted:
            self.onsetline.label_enabled = self.checkbox_label.isChecked()
            self.onsetline.label_time_enabled = self.checkbox_time.isChecked()
            self.onsetline.label_temp_enabled = self.checkbox_temp.isChecked()
            self.onsetline.label_dta_enabled = self.checkbox_dta.isChecked()
        return result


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
