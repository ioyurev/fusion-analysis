from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pytest
from fusion_common import (
    ChannelDescriptor,
    MeasurementManifest,
    MeasurementRecord,
    save_fus,
)

from fusion_analysis.importers import load_fusion_measurement

if TYPE_CHECKING:
    from pathlib import Path

    from PySide6.QtWidgets import QApplication, QWidget


def test_split_preserves_y_offset_and_segment_tristate(
    tmp_path: Path,
    qapp: QApplication,
    fail_on_unhandled_qt_exception: list[str],
) -> None:
    from PySide6.QtCore import Qt

    from fusion_analysis.main_window import MainWindow

    assert qapp is not None
    t_s = np.linspace(0.0, 600.0, 121)
    temp_c = 100.0 + 5.0 * (t_s / 60.0)
    dta_mv = np.exp(-(((t_s / 60.0) - 5.0) ** 2) / 0.5)
    emf_mv = np.linspace(1.0, 10.0, 121)
    fus_p = tmp_path / "split_dy_tristate.fus"
    save_fus(
        MeasurementRecord(
            manifest=MeasurementManifest(
                sample="SplitDy",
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
        fus_p,
    )

    win = MainWindow(scale=1.0)
    try:
        win.measurement_data = load_fusion_measurement(fus_p)
        win.init_measurement()
        seg0, *_ = win.plotter.segments_dta
        seg_item0, *_ = win.treewidget_handler.list_segments
        # DTA и Temp. видимы, EMF скрыта по умолчанию -> PartiallyChecked
        assert seg_item0.checkState(0) == Qt.CheckState.PartiallyChecked

        # Интерактивное переключение DTA в off, остаётся только Temp. -> PartiallyChecked
        dta_item = win.treewidget_handler.curve_items[(0, "DTA")]
        dta_item.setCheckState(0, Qt.CheckState.Unchecked)
        assert seg_item0.checkState(0) == Qt.CheckState.PartiallyChecked

        # Сдвиг Temp. по Y сохраняется на обоих дочерних сегментах после Split
        seg0.curves["Temp."].set_y_shift(15.0)
        seg0.curves["DTA"].set_y_shift(-2.5)
        win.plotter.select_curve_directly(seg0.curves["Temp."])
        win.on_click_splittool_start()
        win.spinbox_t.setValue(5.0)
        win.on_click_splittool_done(apply=True)

        assert len(win.plotter.segments_dta) == 2
        for seg_i, seg_new in enumerate(win.plotter.segments_dta):
            assert seg_new.curves["Temp."].y_offset == pytest.approx(15.0)
            assert seg_new.curves["DTA"].y_offset == pytest.approx(-2.5)
            assert seg_new.curves["Temp."].get_visible() is True
            assert seg_new.curves["DTA"].get_visible() is False
            assert seg_new.curves["EMF"].get_visible() is False
            assert (
                win.treewidget_handler.list_segments[seg_i].checkState(0)
                == Qt.CheckState.PartiallyChecked
            )
        assert fail_on_unhandled_qt_exception == []
    finally:
        win.set_dirty(False)
        win.close()
        win.deleteLater()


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
    from fusion_analysis.segment_properties_window import PeakPropertiesWindow
    from fusion_analysis.summary_table_dialog import (
        SUMMARY_TABLE_HEADERS,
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
