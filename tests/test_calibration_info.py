from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pytest
from fusion_common import (
    AdditivePolynomialCalibration,
    CalibrationType,
    ChannelDescriptor,
    CjcData,
    DirectPolynomialCalibration,
    IdentityCalibration,
    MeasurementManifest,
    MeasurementRecord,
    Standard,
    make_xa_thermocouple,
)

from fusion_analysis.calibration_dialog import TemperatureTractDialog
from fusion_analysis.calibration_info import (
    extract_temperature_tract_summary,
    format_tract_html_suffix,
    is_temp_outside_calibration,
)
from fusion_analysis.session_controller import format_passport_html
from fusion_analysis.video_overlay.models import record_to_video_measurement
from fusion_analysis.video_overlay.widgets import SessionInfoWidget

if TYPE_CHECKING:
    from PySide6.QtWidgets import QApplication


def _make_record(calibration: object) -> MeasurementRecord:
    sensor = make_xa_thermocouple()
    cjc = CjcData(temperature=24.5, e_cold=0.98)
    return MeasurementRecord(
        manifest=MeasurementManifest(
            sample="SmS",
            channels=[
                ChannelDescriptor(column="time", label="Время", unit="s"),
                ChannelDescriptor(column="emf_1", label="ЭДС", unit="mV"),
                ChannelDescriptor(
                    column="temperature",
                    label="Температура",
                    unit="°C",
                    sensor=sensor,
                    cjc=cjc,
                    calibration=calibration,  # type: ignore[arg-type]
                ),
            ],
        ),
        data={
            "time": np.array([0.0, 60.0, 120.0]),
            "emf_1": np.array([1.0, 10.0, 20.0]),
            "temperature": np.array([100.0, 300.0, 500.0]),
        },
        source_path=Path("sample.fus"),
    )


def test_extract_summary_statuses_and_extrapolation() -> None:
    imp_s = extract_temperature_tract_summary(None)
    assert imp_s.cal_status == "Нет данных (импорт)"
    assert not imp_s.has_extrapolation

    id_s = extract_temperature_tract_summary(_make_record(IdentityCalibration()))
    assert id_s.cal_status == "Выключена"
    assert id_s.cjc_temp_c == pytest.approx(24.5)
    assert id_s.sensor_short_name == "ТХА (тип K)"

    dir_s = extract_temperature_tract_summary(
        _make_record(DirectPolynomialCalibration(coefficients_desc=[0.0, 1.0, 0.0]))
    )
    assert dir_s.cal_status == "Прямой полином (архив)"

    stds = [
        Standard(name="In", t_theor=156.6, t_exp=155.6),
        Standard(name="Sn", t_theor=231.9, t_exp=230.4),
        Standard(name="Zn", t_theor=419.5, t_exp=417.5),
    ]
    quad_cal = AdditivePolynomialCalibration.from_standards(
        name="LabQuad",
        standards=stds,
        calibration_type=CalibrationType.QUADRATIC,
    )
    quad_s = extract_temperature_tract_summary(
        _make_record(quad_cal), temp_values=np.array([100.0, 300.0, 500.0])
    )
    assert quad_s.cal_status == "LabQuad"
    assert quad_s.has_extrapolation is True
    assert "Экстраполяция" in quad_s.extrapolation_warning
    assert is_temp_outside_calibration(quad_s, 100.0) is True
    assert is_temp_outside_calibration(quad_s, 300.0) is False
    assert "LabQuad" in format_tract_html_suffix(quad_s)
    assert "LabQuad" in format_passport_html({"sample": "SmS"}, tract=quad_s)

    pw_cal = AdditivePolynomialCalibration.from_standards(
        name="LabPW",
        standards=stds,
        calibration_type=CalibrationType.PIECEWISE,
    )
    pw_s = extract_temperature_tract_summary(
        _make_record(pw_cal), temp_values=np.array([100.0, 300.0, 500.0])
    )
    assert pw_s.has_extrapolation is True
    assert "краевая поправка" in pw_s.extrapolation_warning


def test_tract_dialog_and_session_info_widget(qapp: QApplication) -> None:
    assert qapp is not None
    cal = AdditivePolynomialCalibration.from_standards(
        name="VTA_Lin",
        standards=[
            Standard(name="In", t_theor=156.6, t_exp=155.6),
            Standard(name="Zn", t_theor=419.5, t_exp=417.5),
        ],
        calibration_type=CalibrationType.LINEAR,
    )
    rec = _make_record(cal)
    loaded = record_to_video_measurement(rec)
    assert loaded.info.tract_summary is not None

    dlg = TemperatureTractDialog(loaded.info.tract_summary)
    widget = SessionInfoWidget()
    try:
        assert not dlg.isModal()
        assert dlg.table_standards.rowCount() == 2
        assert dlg.lbl_extrap_warn.isHidden() is False

        widget.set_measurement_info(loaded.info)
        assert widget.btn_tract_details.isEnabled()
        assert widget.panel_measurement.warning_label.isHidden() is False

        widget.set_measurement_info(None)
        assert not widget.btn_tract_details.isEnabled()
    finally:
        dlg.close()
        dlg.deleteLater()
        widget.close()
        widget.deleteLater()
