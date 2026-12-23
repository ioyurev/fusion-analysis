from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pytest
from fusion_common import (
    ChannelDescriptor,
    MeasurementManifest,
    MeasurementRecord,
    is_newer_version,
    save_fus,
)

from fusion_analysis.config import read_config, write_config
from fusion_analysis.helpers import (
    BEZIER_TYPE,
    LINEAR_TYPE,
    SIGMOIDAL_TYPE,
    STEPPED_TYPE,
    calc_peakonset,
    centered_moving_average,
    derivative_data,
    make_peakbaseline,
)
from fusion_analysis.importers import (
    load_fusion_measurement,
    save_measurement_analysis,
)

if TYPE_CHECKING:
    from pathlib import Path

    from PySide6.QtWidgets import QApplication, QWidget


def test_config_roundtrip_fixes_color_slice_bug(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.json"
    cfg = read_config(cfg_file)
    assert cfg.Plotter.default_heat_color == [0.851, 0.275, 0.059]
    assert cfg.Plotter.default_cool_color == [0.008, 0.518, 0.78]

    cfg.Plotter.default_heat_color = [0.5, 0.25, 0.75]
    write_config(cfg, path=cfg_file)
    reloaded = read_config(cfg_file)
    assert reloaded.Plotter.default_heat_color == [0.5, 0.25, 0.75]


def test_any_channel_smoothing_and_separate_fusa_file(tmp_path: Path) -> None:
    t_arr = np.linspace(0.0, 10.0, 41)
    temp_arr = np.linspace(25.0, 500.0, 41) + np.sin(t_arr * 3.0)
    dta_arr = np.sin(t_arr)

    dta_rec = MeasurementRecord(
        manifest=MeasurementManifest(
            sample="Sm2S3",
            operator="Tester",
            channels=[
                ChannelDescriptor(column="time", label="Время", unit="s"),
                ChannelDescriptor(column="temperature", label="Температура", unit="°C"),
                ChannelDescriptor(
                    column="dta",
                    label="ДТА",
                    unit="mV",
                    metadata={"exo_up": True},
                ),
            ],
        ),
        data={"time": t_arr, "temperature": temp_arr, "dta": dta_arr},
    )
    raw_fus_path = tmp_path / "sample_raw.fus"
    save_fus(dta_rec, raw_fus_path)
    raw_bytes_before = raw_fus_path.read_bytes()

    m_data = load_fusion_measurement(raw_fus_path)
    assert "DTA" in m_data.available_channels
    assert "Temp." in m_data.available_channels

    # Сглаживаем и кривую DTA, и кривую температуры Temp.
    m_data.apply_channel_smoothing("DTA", 2)
    m_data.apply_channel_smoothing("Temp.", 3)
    m_data.analysis_state["deriv_channel"] = "Temp."
    m_data.analysis_state["split_times"] = [5.0]

    fusa_path = tmp_path / "sample_analyzed.fusa"
    saved_path = save_measurement_analysis(m_data, fusa_path)
    assert saved_path == fusa_path

    # Сырой файл .fus остался побитово неизменным
    assert raw_fus_path.read_bytes() == raw_bytes_before

    # Из отдельного файла .fusa восстанавливаются все сглаженные каналы и состояние анализа
    reloaded = load_fusion_measurement(fusa_path)
    first_seg, *_ = m_data.segments
    rel_seg, *_ = reloaded.segments
    assert np.allclose(rel_seg["DTA"], first_seg["DTA"])
    assert np.allclose(rel_seg["Temp."], first_seg["Temp."])
    assert reloaded.smoothing_windows.get("DTA") == 2
    assert reloaded.smoothing_windows.get("Temp.") == 3
    assert reloaded.analysis_state.get("deriv_channel") == "Temp."
    assert reloaded.analysis_state.get("split_times") == [5.0]


def test_peak_baseline_and_arbitrary_derivative_math() -> None:
    x = np.linspace(0.0, 100.0, 201)
    y = np.exp(-((x - 50.0) ** 2) / 50.0)
    dy = derivative_data(x, y)

    temp_curve = 25.0 + 10.0 * x
    dtemp_dt = derivative_data(x, temp_curve)
    assert np.allclose(dtemp_dt[1:], 10.0, atol=1e-6)

    lin_curve = make_peakbaseline(LINEAR_TYPE, 20, 180, x.tolist(), y.tolist())
    assert len(lin_curve.values) == 161

    bez_curve = make_peakbaseline(BEZIER_TYPE, 20, 180, x.tolist(), y.tolist())
    assert len(bez_curve.values) == 161

    # Пик со ступенькой базовой линии (скачок теплоёмкости Delta Cp по ур. 71 Haines et al.)
    step_bg = np.where(x < 50.0, 0.0, 0.5)
    y_step = step_bg + np.exp(-((x - 50.0) ** 2) / 30.0)
    sig_curve = make_peakbaseline(SIGMOIDAL_TYPE, 20, 180, x.tolist(), y_step.tolist())
    assert len(sig_curve.values) == 161
    first_b, *_, last_b = sig_curve.values
    assert float(first_b) == pytest.approx(0.0, abs=0.05)
    assert float(last_b) == pytest.approx(0.5, abs=0.05)

    stepped_curve = make_peakbaseline(
        STEPPED_TYPE, 20, 180, x.tolist(), y_step.tolist()
    )
    assert len(stepped_curve.values) == 161
    s_first, *_, s_last = stepped_curve.values
    assert float(s_first) == pytest.approx(0.0, abs=0.05)
    assert float(s_last) == pytest.approx(0.5, abs=0.05)

    onset = calc_peakonset(
        t1=30.0,
        t2=50.0,
        data_t=x,
        data_dta=y,
        data_ddta=dy,
        expr_baseline=lin_curve.expr,
        is_onset=True,
        peak_exo=1,
    )
    assert 0 <= onset.baseline_idx <= onset.tangent_idx < len(x)

    # Кривая охлаждения: температура убывает от 1000 °C до 800 °C вдоль времени
    temp_cool = np.linspace(1000.0, 800.0, 201)
    dta_cool = np.exp(-((temp_cool - 900.0) ** 2) / 50.0)
    ddta_dtemp_cool = derivative_data(temp_cool, dta_cool)
    cool_onset = calc_peakonset(
        t1=900.0,
        t2=950.0,
        data_t=temp_cool,
        data_dta=dta_cool,
        data_ddta=ddta_dtemp_cool,
        expr_baseline=lambda t_val: np.zeros_like(t_val, dtype=float),
        is_onset=True,
        peak_exo=1,
    )
    # Ликвидус (начало кристаллизации при охлаждении) лежит выше 900 °C (индекс <= 100)
    assert 0 < cool_onset.baseline_idx <= cool_onset.tangent_idx < 100

    assert len(centered_moving_average(x, 5)) == len(x)


def test_ictac_segment_thermal_type_classification() -> None:
    from fusion_analysis.measurement_data import (
        ThermalType,
        classify_segment_thermal_type,
    )

    # Полный цикл нагрев 25 -> 1200 -> охлаждение 25 не должен считаться изотермой
    cycle = np.concatenate(
        (np.linspace(25.0, 1200.0, 50), np.linspace(1200.0, 25.0, 50))
    )
    t_type, label = classify_segment_thermal_type(cycle)  # noqa: PU001
    assert t_type is ThermalType.HEAT
    assert "1200" in label

    iso = np.array([500.0, 500.3, 499.8, 500.1])
    iso_type, iso_label = classify_segment_thermal_type(iso)  # noqa: PU001
    assert iso_type is ThermalType.ISOTHERMAL
    assert "Изотерма" in iso_label


def test_first_and_second_derivatives_in_any_axes_and_smoothing(
    tmp_path: Path,
) -> None:
    t_s = np.linspace(0.0, 600.0, 101)  # 0..10 мин
    temp_c = 25.0 + 3.0 * (t_s / 60.0) ** 2  # T(t) = 25 + 3*t_min^2
    dta_mv = np.sin(t_s / 60.0)

    rec = MeasurementRecord(
        manifest=MeasurementManifest(
            sample="Al-Si",
            channels=[
                ChannelDescriptor(column="time", label="Время", unit="s"),
                ChannelDescriptor(column="temperature", label="Температура", unit="°C"),
                ChannelDescriptor(column="dta", label="ДТА", unit="mV"),
            ],
        ),
        data={"time": t_s, "temperature": temp_c, "dta": dta_mv},
    )
    fus_p = tmp_path / "ca_cca.fus"
    save_fus(rec, fus_p)

    m = load_fusion_measurement(fus_p)
    # 1-я производная температуры по времени: d(Temp.)/d(Time) = 6 * t_min
    ch_d1 = m.compute_derivative_channel("Temp.", "Time", order=1)
    assert ch_d1 == "d(Temp.)/d(Time)"
    assert ch_d1 in m.available_channels

    # 2-я производная температуры по времени: d²(Temp.)/d(Time)² ≈ 6.0
    ch_d2 = m.compute_derivative_channel("Temp.", "Time", order=2)
    assert ch_d2 == "d²(Temp.)/d(Time)²"
    seg0, *_ = m.segments
    assert np.allclose(seg0[ch_d2][3:], 6.0, atol=0.2)

    # Производная в других осях: d(DTA)/d(Temp.) и её сглаживание как обычного 1D-массива
    ch_dt = m.compute_derivative_channel("DTA", "Temp.", order=1)
    assert ch_dt == "d(DTA)/d(Temp.)"
    m.apply_channel_smoothing(ch_dt, 2)
    assert m.smoothing_windows[ch_dt] == 2


def test_chalcogenide_glass_transition_and_fraser_suzuki_math() -> None:
    from fusion_analysis.helpers import (
        compute_glass_transition_metrics,
        estimate_fraser_suzuki_asymmetry,
        fraser_suzuki_curve,
    )

    t_grid = np.linspace(100.0, 300.0, 401)
    # Асимметричный пик кристаллизации ЖМА (a3 = -0.25) при Tp = 200 °C, FWHM = 20 °C
    fs_peak = fraser_suzuki_curve(
        t_grid, height=5.0, center=200.0, fwhm=20.0, asymmetry=-0.25
    )
    peak_i = int(np.argmax(fs_peak))
    assert float(t_grid[peak_i]) == pytest.approx(200.0, abs=0.5)
    a3_est = estimate_fraser_suzuki_asymmetry(t_grid, fs_peak, peak_i)
    assert a3_est == pytest.approx(-0.25, abs=0.05)

    # Ступень стеклования при Tg = 180 °C со скачком Delta Y = 1.0
    y_glass_step = 0.5 * (1.0 + np.tanh((t_grid - 180.0) / 4.0))
    metrics = compute_glass_transition_metrics(t_grid, y_glass_step, 40, 360)
    assert metrics.tg_mid == pytest.approx(180.0, abs=1.0)
    assert metrics.t_inflection == pytest.approx(180.0, abs=1.0)
    assert metrics.t_fictive == pytest.approx(180.0, abs=1.0)
    assert metrics.delta_y_step == pytest.approx(1.0, abs=0.05)


def test_setaram_import_preserves_sample_mass_mg(tmp_path: Path) -> None:
    from fusion_analysis.importers import import_setaram_txt

    txt = tmp_path / "setaram.txt"
    txt.write_text(
        "Header\nTime\tSample temperature\tHeatFlow\tTG\n"
        "Units\ts\tC\tmW\tmg\n"
        "0.0\t25.0\t0.1\t0.0\n"
        "60.0\t125.0\t0.5\t-5.0\n",
        encoding="cp1251",
    )
    m = import_setaram_txt(txt, startmass=50.0)
    assert m.info.get("sample_mass_mg") == pytest.approx(50.0)
    seg0, *_ = m.segments
    assert float(seg0["Mass"][-1]) == pytest.approx(90.0)  # noqa: MI001


def test_hildal_perepezko_nonuniform_melting_and_tau_metrics() -> None:
    from fusion_analysis.helpers import compute_melting_range_and_tau_metrics

    # Неравномерный нагрев: T(t) ускоряется со временем
    t_min = np.linspace(0.0, 10.0, 1001)
    temp_c = 500.0 + 20.0 * t_min + 2.0 * (t_min**2)
    # Пик начинается при t = 3.0 мин, достигает максимума при t = 5.0 мин
    # и релаксирует по экспоненте с постоянной времени tau = 12 с (0.2 мин)
    dev = np.zeros_like(t_min)
    rising = (t_min >= 3.0) & (t_min <= 5.0)
    dev[rising] = ((t_min[rising] - 3.0) / 2.0) ** 2
    falling = t_min > 5.0
    dev[falling] = np.exp(-(t_min[falling] - 5.0) / 0.2)

    pk_idx = int(np.argmax(dev))
    mm = compute_melting_range_and_tau_metrics(t_min, temp_c, dev, pk_idx)
    expected_t_init = float(np.interp(3.0 + 2.0 * np.sqrt(0.02), t_min, temp_c))
    expected_t_corr = float(np.interp(5.0 - 0.2, t_min, temp_c))
    assert mm.t_init_dev == pytest.approx(expected_t_init, abs=1.5)
    assert mm.tau_relax_sec == pytest.approx(12.0, abs=0.5)
    assert mm.temp_lag_corrected == pytest.approx(expected_t_corr, abs=1.0)

    from fusion_analysis.segment_properties_window import (
        SUMMARY_TABLE_HEADERS,
        build_peaks_summary_rows,
    )

    assert len(SUMMARY_TABLE_HEADERS) == 12
    assert build_peaks_summary_rows([]) == []

    from fusion_analysis.helpers import format_peak_quantity

    q_mv = format_peak_quantity(1.5, "mV", 1)
    assert q_mv.units == "мВ·с"
    q_mw = format_peak_quantity(1.0, "mW", -1, mass_mg=10.0)
    assert q_mw.units == "Дж/г"
    assert q_mw.magnitude == pytest.approx(-6.0)


def test_segment_add_peak_and_onset_Creation(plotter_host: QWidget) -> None:
    from fusion_analysis.measurement_data import ThermalType
    from fusion_analysis.plotter import Plotter

    plotter = Plotter(plotter_host, scale=1.0)
    try:
        plotter.units = {"Time": "min", "Temp.": "°C", "DTA": "mV"}
        t_min = np.linspace(0.0, 10.0, 201)
        temp_c = 100.0 + 50.0 * t_min
        dta_mv = np.exp(-((t_min - 5.0) ** 2) / 0.5)
        seg = plotter.addSegment(
            df={"Time": t_min, "Temp.": temp_c, "DTA": dta_mv},
            index=0,
            thermal_type=ThermalType.HEAT,
            temp_axis="Temp.",
        )
        peak = seg.addPeak(t1=2.0, t2=8.0, baseline_type=0)
        assert peak.ann is not None
        onset_line = peak.onset(t1=3.0, t2=5.0, is_onset=True)
        assert onset_line.ann is not None
    finally:
        plotter.on_close()


def test_restore_analysis_state_handles_newer_baseline_and_version_check(
    plotter_host: QWidget,
) -> None:
    from fusion_analysis.measurement_data import ThermalType
    from fusion_analysis.plotter import Plotter

    assert is_newer_version("0.4.0", "0.3.2") is True
    assert is_newer_version("v1.0", "0.3.2") is True
    assert is_newer_version("0.3.2", "0.3.2") is False
    assert is_newer_version("0.3.1", "0.3.2") is False
    assert is_newer_version("", "0.3.2") is False

    plotter = Plotter(plotter_host, scale=1.0)
    plotter.units = {"Time": "min", "Temp.": "°C", "DTA": "mV"}
    t_min = np.linspace(0.0, 10.0, 201)
    temp_c = 100.0 + 50.0 * t_min
    dta_mv = np.exp(-((t_min - 5.0) ** 2) / 0.5)
    seg = plotter.addSegment(
        df={"Time": t_min, "Temp.": temp_c, "DTA": dta_mv},
        index=0,
        thermal_type=ThermalType.HEAT,
        temp_axis="Temp.",
    )

    future_state = {
        "segments": [
            {
                "curves": {
                    "DTA": {
                        "peaks": [
                            {
                                "t1": 2.0,
                                "t2": 8.0,
                                "baseline_type": 0,
                                "onsets": [
                                    {"ci": 10, "bi": 5, "is_onset": True},
                                    {"ci": 999999, "bi": 5, "is_onset": False},
                                ],
                            },
                            {
                                "t1": 2.0,
                                "t2": 8.0,
                                "baseline_type": 99,
                                "onsets": [],
                            },
                        ]
                    }
                }
            }
        ]
    }
    try:
        warnings_list = plotter.restore_analysis_state(future_state)
        assert len(warnings_list) == 2
        assert len(seg.peaks) == 1
        first_peak, *_ = seg.peaks
        assert len(first_peak.onset_lines) == 1
    finally:
        plotter.on_close()


def test_dialog_cancel_and_title_star_and_main_window_guards(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys

    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QWidget

    from fusion_analysis.main_window import MainWindow
    from fusion_analysis.measurement_data import ThermalType
    from fusion_analysis.plotter import Plotter
    from fusion_analysis.segment_properties_window import (
        OnsetPropertiesWindow,
        SegmentPropertiesWindow,
    )

    _app = QApplication.instance() or QApplication(sys.argv)
    host = QWidget()
    plotter = Plotter(host, scale=1.0)
    plotter.units = {"Time": "min", "Temp.": "°C", "DTA": "mV"}
    t_min = np.linspace(0.0, 10.0, 101)
    seg = plotter.addSegment(
        df={
            "Time": t_min,
            "Temp.": 100.0 + 50.0 * t_min,
            "DTA": np.exp(-((t_min - 5.0) ** 2) / 0.5),
        },
        index=0,
        thermal_type=ThermalType.HEAT,
        temp_axis="Temp.",
    )
    peak = seg.addPeak(t1=2.0, t2=8.0, baseline_type=0)
    onset = peak.onset(t1=3.0, t2=5.0, is_onset=True)
    orig_label_enabled = onset.label_enabled
    orig_temp_enabled = onset.label_temp_enabled

    dlg_onset = OnsetPropertiesWindow(onsetline=onset)
    dlg_onset.checkbox_label.setChecked(not orig_label_enabled)
    dlg_onset.checkbox_temp.setChecked(not orig_temp_enabled)
    monkeypatch.setattr(QDialog, "exec", lambda _self: QDialog.DialogCode.Rejected)
    assert dlg_onset.exec() == QDialog.DialogCode.Rejected
    assert onset.label_enabled is orig_label_enabled
    assert onset.label_temp_enabled is orig_temp_enabled

    dlg_seg = SegmentPropertiesWindow(segment=seg)
    dlg_seg.setWindowTitle(f"{dlg_seg._base_title} *")
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QColorDialog

    monkeypatch.setattr(QColorDialog, "getColor", lambda _self: QColor("#123456"))
    dlg_seg.change_color()
    dlg_seg.change_color()
    assert dlg_seg.windowTitle().count("*") == 1

    fusa_future = tmp_path / "future.fusa"
    rec = MeasurementRecord(
        manifest=MeasurementManifest(
            sample="FutureSample",
            software_version="99.0.0",
            channels=[
                ChannelDescriptor(column="time", label="Время", unit="s"),
                ChannelDescriptor(column="temperature", label="Температура", unit="°C"),
                ChannelDescriptor(column="dta", label="ДТА", unit="mV"),
            ],
            analysis_state={
                "segments": [
                    {
                        "curves": {
                            "DTA": {
                                "peaks": [{"t1": 0.1, "t2": 0.5, "baseline_type": 99}]
                            }
                        }
                    }
                ]
            },
        ),
        data={
            "time": t_min * 60.0,
            "temperature": 100.0 + 50.0 * t_min,
            "dta": np.exp(-((t_min - 5.0) ** 2) / 0.5),
        },
    )
    save_fus(rec, fusa_future)

    captured_warnings: list[str] = []

    def _fake_warning(
        _parent: QWidget | None,
        _title: str,
        text: str,
    ) -> QMessageBox.StandardButton:
        captured_warnings.append(text)
        return QMessageBox.StandardButton.Ok

    monkeypatch.setattr(QMessageBox, "warning", _fake_warning)

    win = MainWindow(scale=1.0)
    try:
        win.measurement_data = load_fusion_measurement(fusa_future)
        win.init_measurement()
        assert len(captured_warnings) == 1
        warning_text, *_ = captured_warnings
        assert "99.0.0" in warning_text
        assert "baseline_type" in warning_text or "пропущен" in warning_text
        assert win.action_open.isEnabled()
        assert win.menu_import.isEnabled()
        assert "*" not in win.windowTitle()

        # Взаимная блокировка кнопок тулбара при открытии инструмента Peak
        win.plotter.select_curve_directly(win.plotter.segments_dta[0])  # noqa: MI001
        win.sync_toolbar_enabled()
        win.on_click_peaktool_start()
        for btn in (
            win.btn_shiftsegment,
            win.btn_split,
            win.btn_peaktool,
            win.btn_onsettool,
            win.btn_endtool,
            win.btn_smoothtool,
            win.btn_derivtool,
        ):
            assert not btn.isEnabled()
        win.on_click_peaktool_done(apply=False)
        assert win.btn_peaktool.isEnabled()
        assert win.btn_smoothtool.isEnabled()

        from fusion_analysis.measurement_data import display_channel_name
        from fusion_analysis.plot_canvas import (
            get_combobox_channel_key,
            set_combobox_channel_key,
        )

        # Автопереключение на Time при Split и возврат прежней оси при отмене
        set_combobox_channel_key(win.combobox_xaxis, "Temp.")
        assert win.combobox_xaxis.currentText() == "Температура"
        assert display_channel_name("d(DTA)/d(Time)") == "d(ДТА)/d(Время)"
        win.on_click_splittool_start()
        assert get_combobox_channel_key(win.combobox_xaxis) == "Time"
        win.on_click_splittool_done(apply=False)
        assert get_combobox_channel_key(win.combobox_xaxis) == "Temp."

        # Защита от потери несохранённых изменений при закрытии файла
        win.set_dirty(True)
        assert "*" in win.windowTitle()
        monkeypatch.setattr(QMessageBox, "exec", lambda _self: 0)
        monkeypatch.setattr(QMessageBox, "clickedButton", lambda _self: None)
        win.on_click_close()
        assert win.measurement_is_opened
        win.set_dirty(False)
        win.on_click_close()
        assert not win.measurement_is_opened
    finally:
        win.set_dirty(False)
        win.close()
        win.deleteLater()


def test_undo_redo_split_peak_and_shift_persists_across_xaxis(
    tmp_path: Path,
) -> None:
    import sys

    from PySide6.QtWidgets import QApplication

    from fusion_analysis.main_window import MainWindow

    _app = QApplication.instance() or QApplication(sys.argv)
    t_s = np.linspace(0.0, 600.0, 121)
    temp_c = 100.0 + 5.0 * (t_s / 60.0)
    dta_mv = np.exp(-(((t_s / 60.0) - 5.0) ** 2) / 0.5)
    fus_p = tmp_path / "undo_shift.fus"
    save_fus(
        MeasurementRecord(
            manifest=MeasurementManifest(
                sample="UndoSample",
                channels=[
                    ChannelDescriptor(column="time", label="Время", unit="s"),
                    ChannelDescriptor(
                        column="temperature", label="Температура", unit="°C"
                    ),
                    ChannelDescriptor(column="dta", label="ДТА", unit="mV"),
                ],
            ),
            data={"time": t_s, "temperature": temp_c, "dta": dta_mv},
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

        # Инлайн-сдвиг сохраняется при смене оси X
        win.on_click_shifttool_start()
        win.spinbox_shift_dy.setValue(2.5)
        win.on_click_shifttool_done(apply=True)
        shifted_seg, *_ = win.plotter.segments_dta
        assert shifted_seg.y_offset == pytest.approx(2.5)
        assert win.action_undo.isEnabled()

        from fusion_analysis.plot_canvas import set_combobox_channel_key

        set_combobox_channel_key(win.combobox_xaxis, "Temp.")
        shifted_seg, *_ = win.plotter.segments_dta
        assert shifted_seg.y_offset == pytest.approx(2.5)

        # Undo/Redo сдвига
        win.on_click_undo()
        restored_seg, *_ = win.plotter.segments_dta
        assert restored_seg.y_offset == pytest.approx(0.0)
        assert win.action_redo.isEnabled()
        win.on_click_redo()
        redone_seg, *_ = win.plotter.segments_dta
        assert redone_seg.y_offset == pytest.approx(2.5)

        # Split -> Undo восстанавливает 1 сегмент -> Redo возвращает 2 сегмента
        set_combobox_channel_key(win.combobox_xaxis, "Time")
        seg_cur, *_ = win.plotter.segments_dta
        win.plotter.select_curve_directly(seg_cur)
        win.on_click_splittool_start()
        win.spinbox_t.setValue(5.0)
        win.on_click_splittool_done(apply=True)
        assert len(win.plotter.segments_dta) == 2

        win.on_click_undo()
        assert len(win.plotter.segments_dta) == 1
        win.on_click_redo()
        assert len(win.plotter.segments_dta) == 2
    finally:
        win.set_dirty(False)
        win.close()
        win.deleteLater()


def test_g4_smoothing_units_recent_files_passport_and_empty_state(
    tmp_path: Path,
) -> None:
    import sys

    from PySide6.QtWidgets import QApplication

    from fusion_analysis.config import (
        AnalysisConfig,
        get_last_dir,
        record_recent_file,
        set_last_dir,
    )
    from fusion_analysis.main_window import MainWindow
    from fusion_analysis.main_window_tools import k_to_window_points, window_points_to_k
    from fusion_analysis.session_controller import format_passport_html

    for k_val in (1, 2, 3, 5, 10):
        assert window_points_to_k(k_to_window_points(k_val)) == k_val
    assert k_to_window_points(1) == 0
    assert k_to_window_points(3) == 30

    cfg = AnalysisConfig()
    for i in range(7):
        f = tmp_path / f"s{i}.fus"
        f.write_bytes(b"x")
        record_recent_file(cfg, f)
    assert len(cfg.recent_files) == 5
    first_recent, *_ = cfg.recent_files
    assert first_recent.endswith("s6.fus")
    set_last_dir(cfg, "open_measurement", tmp_path / "s0.fus")
    assert get_last_dir(cfg, "open_measurement") == str(tmp_path)

    passport_html = format_passport_html({"sample": "SmS", "operator": ""})
    assert "SmS" in passport_html
    assert "Оператор" not in passport_html

    _app = QApplication.instance() or QApplication(sys.argv)
    win = MainWindow(scale=1.0)
    try:
        assert win.plot_stack.currentIndex() == 0
        win.update_selector_labels("Mass")
        assert "m₁" in win.label_T1.text()
    finally:
        win.set_dirty(False)
        win.close()
        win.deleteLater()


def test_g5_spotlight_modeless_peak_inspector_and_summary_table(
    plotter_host: QWidget,
) -> None:
    from PySide6.QtCore import Qt

    from fusion_analysis.measurement_data import ThermalType
    from fusion_analysis.plotter import Plotter
    from fusion_analysis.segment_properties_window import (
        SUMMARY_TABLE_HEADERS,
        PeakPropertiesWindow,
        SummaryTableDialog,
    )

    plotter = Plotter(plotter_host, scale=1.0)
    plotter.units = {"Time": "min", "Temp.": "°C", "DTA": "mV"}
    t_min = np.linspace(0.0, 10.0, 101)
    seg = plotter.addSegment(
        df={
            "Time": t_min,
            "Temp.": 100.0 + 50.0 * t_min,
            "DTA": np.exp(-((t_min - 5.0) ** 2) / 0.5),
        },
        index=0,
        thermal_type=ThermalType.HEAT,
        temp_axis="Temp.",
    )
    plotter.plot("Time", "DTA")
    plotter.select_curve_directly(seg.curves["Temp."])
    assert seg.curves["DTA"]._dimmed is True
    assert seg.curves["Temp."]._dimmed is False
    plotter.clear_selection()
    assert seg.curves["DTA"]._dimmed is False

    peak = seg.addPeak(t1=2.0, t2=8.0, baseline_type=0)
    insp = PeakPropertiesWindow(peak)
    try:
        assert not insp.isModal()
        assert insp.tabs.count() == 2
        insp.checkbox_label.setChecked(False)
        assert peak.label_enabled is False
        insp.set_peak(peak)
        assert insp.checkbox_label.isChecked() is False
    finally:
        insp.close()

    assert all("(ур." not in h for h in SUMMARY_TABLE_HEADERS)
    tbl = SummaryTableDialog([seg])
    try:
        assert tbl.table.isSortingEnabled()
        assert tbl.table.alternatingRowColors()
        item0 = tbl.table.item(0, 0)
        item1 = tbl.table.item(0, 1)
        assert item0 is not None
        assert "ДТА" in item0.text()
        assert item1 is not None
        assert bool(item1.textAlignment() & Qt.AlignmentFlag.AlignRight)
    finally:
        tbl.close()
        tbl.deleteLater()
        plotter.on_close()


def test_split_preserves_curve_visibility_and_default_emf_hidden(
    tmp_path: Path,
    qapp: QApplication,
    fail_on_unhandled_qt_exception: list[str],
) -> None:
    from PySide6.QtCore import Qt

    from fusion_analysis.main_window import MainWindow

    assert qapp is not None
    t_s = np.linspace(0.0, 600.0, 121)
    temp_c = 100.0 + 5.0 * (t_s / 60.0)
    emf_mv = np.linspace(1.0, 10.0, 121)
    dta_mv = np.exp(-(((t_s / 60.0) - 5.0) ** 2) / 0.5)

    fus_with_temp = tmp_path / "with_temp.fus"
    save_fus(
        MeasurementRecord(
            manifest=MeasurementManifest(
                sample="WithTemp",
                channels=[
                    ChannelDescriptor(column="time", label="Время", unit="s"),
                    ChannelDescriptor(column="emf", label="ЭДС", unit="mV"),
                    ChannelDescriptor(
                        column="temperature", label="Температура", unit="°C"
                    ),
                    ChannelDescriptor(column="dta", label="ДТА", unit="mV"),
                ],
            ),
            data={
                "time": t_s,
                "emf": emf_mv,
                "temperature": temp_c,
                "dta": dta_mv,
            },
        ),
        fus_with_temp,
    )

    fusa_emf_on = tmp_path / "emf_visible.fusa"
    save_fus(
        MeasurementRecord(
            manifest=MeasurementManifest(
                sample="EmfOn",
                channels=[
                    ChannelDescriptor(column="time", label="Время", unit="s"),
                    ChannelDescriptor(column="emf", label="ЭДС", unit="mV"),
                    ChannelDescriptor(
                        column="temperature", label="Температура", unit="°C"
                    ),
                ],
                analysis_state={
                    "segments": [
                        {
                            "curves": {
                                "EMF": {"visible": True},
                                "Temp.": {"visible": True},
                            }
                        }
                    ]
                },
            ),
            data={"time": t_s, "emf": emf_mv, "temperature": temp_c},
        ),
        fusa_emf_on,
    )

    fus_emf_only = tmp_path / "emf_only.fus"
    save_fus(
        MeasurementRecord(
            manifest=MeasurementManifest(
                sample="EmfOnly",
                channels=[
                    ChannelDescriptor(column="time", label="Время", unit="s"),
                    ChannelDescriptor(column="emf", label="ЭДС", unit="mV"),
                ],
            ),
            data={"time": t_s, "emf": emf_mv},
        ),
        fus_emf_only,
    )

    win = MainWindow(scale=1.0)
    try:
        # 1. При наличии температуры EMF скрыта по умолчанию
        win.measurement_data = load_fusion_measurement(fus_with_temp)
        win.init_measurement()
        seg0, *_ = win.plotter.segments_dta
        assert seg0.curves["Temp."].get_visible() is True
        assert seg0.curves["DTA"].get_visible() is True
        assert seg0.curves["EMF"].get_visible() is False
        emf_item = win.treewidget_handler.curve_items[(0, "EMF")]
        assert emf_item.checkState(0) == Qt.CheckState.Unchecked
        emf_ax, _ = win.plotter.extra_axes["EMF"]  # noqa: PU001
        assert not emf_ax.isVisible()

        # 2. Разрезание сохраняет видимость (оставляем только Temp.)
        seg0.curves["DTA"].set_visible(False)
        win.plotter.select_curve_directly(seg0.curves["Temp."])
        win.on_click_splittool_start()
        win.spinbox_t.setValue(5.0)
        win.on_click_splittool_done(apply=True)
        assert len(win.plotter.segments_dta) == 2
        for seg_i, seg_new in enumerate(win.plotter.segments_dta):
            assert seg_new.curves["Temp."].get_visible() is True
            assert seg_new.curves["DTA"].get_visible() is False
            assert seg_new.curves["EMF"].get_visible() is False
            assert (
                win.treewidget_handler.curve_items[(seg_i, "Temp.")].checkState(0)
                == Qt.CheckState.Checked
            )
            assert (
                win.treewidget_handler.curve_items[(seg_i, "DTA")].checkState(0)
                == Qt.CheckState.Unchecked
            )
            assert (
                win.treewidget_handler.curve_items[(seg_i, "EMF")].checkState(0)
                == Qt.CheckState.Unchecked
            )
        emf_ax_after, _ = win.plotter.extra_axes["EMF"]  # noqa: PU001
        assert not emf_ax_after.isVisible()

        # 3. В проекте .fusa явная видимость EMF восстанавливается
        win.set_dirty(False)
        win.on_click_close()
        win.measurement_data = load_fusion_measurement(fusa_emf_on)
        win.init_measurement()
        seg_fusa, *_ = win.plotter.segments_dta
        assert seg_fusa.curves["EMF"].get_visible() is True

        # 4. Без канала температуры EMF остаётся видимой по умолчанию
        win.set_dirty(False)
        win.on_click_close()
        win.measurement_data = load_fusion_measurement(fus_emf_only)
        win.init_measurement()
        seg_only, *_ = win.plotter.segments_dta
        assert seg_only.curves["EMF"].get_visible() is True
        assert fail_on_unhandled_qt_exception == []
    finally:
        win.set_dirty(False)
        win.close()
        win.deleteLater()
