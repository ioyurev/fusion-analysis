from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pytest

if TYPE_CHECKING:
    from pathlib import Path

    from PySide6.QtWidgets import QApplication, QWidget

from fusion_analysis.measurement_data import ThermalType
from fusion_analysis.onset_math import OnsetMethod, compute_robust_onset
from fusion_analysis.plotter import Plotter


def test_robust_onset_methods_on_noisy_heating_and_cooling() -> None:
    rng = np.random.default_rng(42)
    temp = np.linspace(400.0, 700.0, 301)
    # Истинный излом при T = 520 °C, линейный фронт с наклоном +0.2 мВ/°C и гауссов шум
    true_onset = 520.0
    clean = np.where(temp <= true_onset, 0.0, 0.2 * (temp - true_onset))
    clean = np.where(
        temp > 580.0, 12.0 * np.exp(-(((temp - 580.0) / 30.0) ** 2)), clean
    )
    noisy = clean + rng.normal(0.0, 0.35, size=len(temp))

    def zero_base(x: float | np.ndarray) -> float | np.ndarray:
        return np.zeros_like(x, dtype=float)

    res_sg = compute_robust_onset(
        x1=480.0,
        x2=575.0,
        data_x=temp,
        data_y=noisy,
        expr_baseline=zero_base,
        is_onset=True,
        peak_exo=1,
        method=OnsetMethod.SAVGOL,
        window_pts=15,
    )
    assert res_sg.x_onset == pytest.approx(true_onset, abs=8.0)

    res_lin = compute_robust_onset(
        x1=530.0,
        x2=570.0,
        data_x=temp,
        data_y=noisy,
        expr_baseline=zero_base,
        is_onset=True,
        peak_exo=1,
        method=OnsetMethod.LINEAR_FRONT,
    )
    assert res_lin.x_onset == pytest.approx(true_onset, abs=3.0)

    res_seg = compute_robust_onset(
        x1=460.0,
        x2=570.0,
        data_x=temp,
        data_y=noisy,
        expr_baseline=zero_base,
        is_onset=True,
        peak_exo=1,
        method=OnsetMethod.SEGMENTED,
    )
    assert res_seg.x_onset == pytest.approx(true_onset, abs=3.5)
    assert res_seg.uncertainty_x is not None
    assert 0.0 < res_seg.uncertainty_x < 10.0

    # Проверка охлаждения (температура убывает с индексом от 900 до 700 °C)
    temp_cool = np.linspace(900.0, 700.0, 201)
    true_cool_onset = 820.0
    clean_cool = np.where(
        temp_cool >= true_cool_onset, 0.0, 0.15 * (true_cool_onset - temp_cool)
    )
    noisy_cool = clean_cool + rng.normal(0.0, 0.25, size=len(temp_cool))
    res_cool = compute_robust_onset(
        x1=870.0,
        x2=770.0,
        data_x=temp_cool,
        data_y=noisy_cool,
        expr_baseline=zero_base,
        is_onset=True,
        peak_exo=1,
        method=OnsetMethod.SEGMENTED,
    )
    assert res_cool.x_onset == pytest.approx(true_cool_onset, abs=4.0)


def test_onset_fusa_state_roundtrip_preserves_method_and_search_bounds(
    plotter_host: QWidget,
) -> None:
    plotter = Plotter(plotter_host, scale=1.0)
    plotter.units = {"Time": "min", "Temp.": "°C", "DTA": "mV"}
    t_min = np.linspace(0.0, 10.0, 201)
    temp_c = 400.0 + 30.0 * t_min
    clean_y = np.where(t_min <= 4.0, 0.0, 1.5 * (t_min - 4.0))
    clean_y = np.where(
        t_min > 6.0, 3.0 * np.exp(-(((t_min - 6.0) / 1.0) ** 2)), clean_y
    )
    seg = plotter.addSegment(
        df={"Time": t_min, "Temp.": temp_c, "DTA": clean_y},
        index=0,
        thermal_type=ThermalType.HEAT,
        temp_axis="Temp.",
    )
    pk = seg.addPeak(t1=2.0, t2=8.0, baseline_type=0)
    ol = pk.onset(
        t1=2.5,
        t2=5.8,
        is_onset=True,
        method=OnsetMethod.SEGMENTED,
    )
    assert ol.uncertainty_x is not None
    state = plotter.export_analysis_state()

    plotter2 = Plotter(plotter_host, scale=1.0)
    try:
        plotter2.units = {"Time": "min", "Temp.": "°C", "DTA": "mV"}
        seg2 = plotter2.addSegment(
            df={"Time": t_min, "Temp.": temp_c, "DTA": clean_y},
            index=0,
            thermal_type=ThermalType.HEAT,
            temp_axis="Temp.",
        )
        warnings_list = plotter2.restore_analysis_state(state)
        assert warnings_list == []
        assert len(seg2.peaks) == 1
        pk2, *_ = seg2.peaks
        assert len(pk2.onset_lines) == 1
        ol2, *_ = pk2.onset_lines
        assert ol2.method is OnsetMethod.SEGMENTED
        assert ol2.search_t1_time == pytest.approx(2.5, abs=0.1)
        assert ol2.search_t2_time == pytest.approx(5.8, abs=0.1)
        assert ol2.uncertainty_x is not None
        assert ol2.uncertainty_x == pytest.approx(0.0, abs=1e-6)
    finally:
        plotter.on_close()
        plotter2.on_close()


def test_live_preview_for_peak_and_onset_and_method_controls(
    tmp_path: Path,
) -> None:
    from fusion_common import (
        ChannelDescriptor,
        MeasurementManifest,
        MeasurementRecord,
        save_fus,
    )

    from fusion_analysis.importers import load_fusion_measurement
    from fusion_analysis.main_window import MainWindow

    t_min = np.linspace(0.0, 10.0, 201)
    temp_c = 400.0 + 30.0 * t_min
    clean_y = np.where(t_min <= 4.0, 0.0, 1.5 * (t_min - 4.0))
    clean_y = np.where(
        t_min > 6.0, 3.0 * np.exp(-(((t_min - 6.0) / 1.0) ** 2)), clean_y
    )
    fus_p = tmp_path / "preview.fus"
    save_fus(
        MeasurementRecord(
            manifest=MeasurementManifest(
                sample="PreviewSample",
                channels=[
                    ChannelDescriptor(column="time", label="Время", unit="s"),
                    ChannelDescriptor(
                        column="temperature", label="Температура", unit="°C"
                    ),
                    ChannelDescriptor(column="dta", label="ДТА", unit="mV"),
                ],
            ),
            data={"time": t_min * 60.0, "temperature": temp_c, "dta": clean_y},
        ),
        fus_p,
    )

    win = MainWindow(scale=1.0)
    try:
        win.measurement_data = load_fusion_measurement(fus_p)
        win.init_measurement()
        first_seg, *_ = win.plotter.segments_dta
        win.plotter.select_curve_directly(first_seg)
        win.sync_toolbar_enabled()

        # Живое превью при создании пика
        win.on_click_peaktool_start()
        assert "peak" in win.plotter.preview_artists
        assert "Площадь" in win.lbl_peak_preview.text()
        win.spinbox_T1.setValue(2.5)
        win.spinbox_T2.setValue(8.0)
        assert "peak" in win.plotter.preview_artists
        win.on_click_peaktool_done(apply=False)
        assert win.plotter.preview_artists == {}
        assert len(first_seg.peaks) == 0

        # Применяем пик, проверяем живое превью Onset и переключение методов
        win.on_click_peaktool_start()
        win.spinbox_T1.setValue(2.5)
        win.spinbox_T2.setValue(8.0)
        win.on_click_peaktool_done(apply=True)
        pk, *_ = first_seg.peaks
        assert pk.t1_time == pytest.approx(2.5, abs=0.1)
        assert pk.t2_time == pytest.approx(8.0, abs=0.1)
        win.plotter.select_peak_directly(pk)
        win.sync_toolbar_enabled()

        win.on_click_onsettool_start()
        assert "onset" in win.plotter.preview_artists
        assert "Превью" in win.lbl_onset_preview.text()
        assert win.spinbox_onset_window.isEnabled()

        idx_lin = win.combobox_onset_method.findData(OnsetMethod.LINEAR_FRONT.value)
        win.combobox_onset_method.setCurrentIndex(idx_lin)
        assert not win.spinbox_onset_window.isEnabled()

        idx_seg = win.combobox_onset_method.findData(OnsetMethod.SEGMENTED.value)
        win.combobox_onset_method.setCurrentIndex(idx_seg)
        assert not win.spinbox_onset_window.isEnabled()
        assert len(win.plotter.preview_artists["onset"]["items"]) == 3
        win.spinbox_onsettool_T1.setValue(2.8)
        win.spinbox_onsettool_T2.setValue(5.8)

        win.on_click_onsettool_done(apply=True)
        assert win.plotter.preview_artists == {}
        assert len(pk.onset_lines) == 1
        created_ol, *_ = pk.onset_lines
        assert created_ol.method is OnsetMethod.SEGMENTED

        # Редактирование существующего OnsetLine и отмена возвращают исходный объект
        win._on_edit_requested(created_ol)
        assert win.editing_onset is created_ol
        assert not created_ol.get_visible()
        win.on_click_onsettool_done(apply=False)
        assert created_ol.get_visible()
        assert len(pk.onset_lines) == 1

        # Применение редактирования OnsetLine меняет метод и обратимо через Undo
        win._on_edit_requested(created_ol)
        idx_lin2 = win.combobox_onset_method.findData(OnsetMethod.LINEAR_FRONT.value)
        win.combobox_onset_method.setCurrentIndex(idx_lin2)
        win.on_click_onsettool_done(apply=True)
        assert len(pk.onset_lines) == 1
        edited_ol, *_ = pk.onset_lines
        assert edited_ol.method is OnsetMethod.LINEAR_FRONT
        win.on_click_undo()
        seg_after_undo, *_ = win.plotter.segments_dta
        pk_undone, *_ = seg_after_undo.peaks
        assert pk_undone.onset_lines[0].method is OnsetMethod.SEGMENTED  # noqa: MI001

        # Редактирование существующего Peak: один онсет пересчитывается, второй вне границ отсеивается
        win.plotter.select_peak_directly(pk_undone)
        win.sync_toolbar_enabled()
        win.on_click_onsettool_start(is_onset=False)
        win.spinbox_onsettool_T1.setValue(6.5)
        win.spinbox_onsettool_T2.setValue(7.8)
        win.on_click_onsettool_done(apply=True)
        assert len(pk_undone.onset_lines) == 2

        win._on_edit_requested(pk_undone)
        win.spinbox_T1.setValue(2.0)
        win.spinbox_T2.setValue(6.2)
        win.on_click_peaktool_done(apply=True)
        first_seg_cur, *_ = win.plotter.segments_dta
        new_pk, *_ = first_seg_cur.peaks
        assert new_pk.t2_time == pytest.approx(6.2, abs=0.1)
        assert len(new_pk.onset_lines) == 1
        assert new_pk.onset_lines[0].is_onset is True  # noqa: MI001
        win.on_click_undo()
        restored_seg, *_ = win.plotter.segments_dta
        assert len(restored_seg.peaks[0].onset_lines) == 2  # noqa: MI001
    finally:
        win.set_dirty(False)
        win.close()
        win.deleteLater()


def test_selector_nonzero_start_no_unhandled_qt_exception(
    tmp_path: Path,
    qapp: QApplication,
    fail_on_unhandled_qt_exception: list[str],
) -> None:
    from fusion_common import (
        ChannelDescriptor,
        MeasurementManifest,
        MeasurementRecord,
        save_fus,
    )

    from fusion_analysis.importers import load_fusion_measurement
    from fusion_analysis.main_window import MainWindow

    assert qapp is not None
    # Регресс-тест на реальный сценарий Platinum.Tda: t_min > 0.0 (сдвигает QDoubleSpinBox при setRange)
    t_min = np.linspace(0.5, 10.5, 201)
    temp_c = 400.0 + 30.0 * t_min
    clean_y = np.where(t_min <= 4.5, 0.0, 1.5 * (t_min - 4.5))
    clean_y = np.where(
        t_min > 6.5, 3.0 * np.exp(-(((t_min - 6.5) / 1.0) ** 2)), clean_y
    )
    fus_p = tmp_path / "nonzero_start.fus"
    save_fus(
        MeasurementRecord(
            manifest=MeasurementManifest(
                sample="NonZeroStart",
                channels=[
                    ChannelDescriptor(column="time", label="Время", unit="s"),
                    ChannelDescriptor(
                        column="temperature", label="Температура", unit="°C"
                    ),
                    ChannelDescriptor(column="dta", label="ДТА", unit="mV"),
                ],
            ),
            data={"time": t_min * 60.0, "temperature": temp_c, "dta": clean_y},
        ),
        fus_p,
    )

    win = MainWindow(scale=1.0)
    try:
        win.measurement_data = load_fusion_measurement(fus_p)
        win.init_measurement()
        first_seg, *_ = win.plotter.segments_dta
        win.plotter.select_curve_directly(first_seg)
        win.sync_toolbar_enabled()

        win.on_click_peaktool_start()
        assert win.plotter.selector1 is not None
        assert win.plotter.selector1.line is not None
        assert win.plotter.selector2 is not None
        assert win.plotter.selector2.line is not None
        win.spinbox_T1.setValue(2.5)
        win.spinbox_T2.setValue(8.5)
        win.on_click_peaktool_done(apply=True)

        pk, *_ = first_seg.peaks
        win.plotter.select_peak_directly(pk)
        win.sync_toolbar_enabled()
        win.on_click_onsettool_start()
        assert win.plotter.selector1 is not None
        assert win.plotter.selector1.line is not None
        win.on_click_onsettool_done(apply=False)
        assert fail_on_unhandled_qt_exception == []
    finally:
        win.set_dirty(False)
        win.close()
        win.deleteLater()
