from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pytest

from fusion_analysis.importers import (
    load_fusion_measurement,
    save_measurement_analysis,
)
from fusion_analysis.max6675_importer import import_max6675_csv
from fusion_analysis.measurement_data import (
    ThermalType,
    classify_segment_thermal_type,
    display_channel_name,
)

if TYPE_CHECKING:
    from pathlib import Path

    from PySide6.QtWidgets import QWidget


def test_import_max6675_csv_parses_header_and_error_gaps(tmp_path: Path) -> None:
    csv_path = tmp_path / "run_01.csv"
    csv_path.write_text(
        "# format=nano-max6675-csv-v1\n"
        "# started_at=2026-12-29 14:00:00\n"
        "# port=COM3\n"
        "# offset_1_c=-1.50\n"
        "# offset_2_c=0.75\n"
        "time_s,t1_c,status_1,t2_c,status_2\n"
        "0.000,25.25,OK,26.00,OK\n"
        "0.250,,OPEN,26.50,OK\n"
        "0.500,25.75,OK,,NO_COMM\n",
        encoding="utf-8",
    )

    m_data = import_max6675_csv(csv_path)
    assert m_data.available_channels == ["Temp.", "Temp. 2"]
    assert m_data.has_tempdata is True
    assert m_data.has_massdata is False
    assert display_channel_name("Temp. 2") == "Температура 2"
    comment = str(m_data.info.get("comment", ""))
    assert "offset_1: -1.50 °C" in comment
    assert "offset_2: 0.75 °C" in comment
    assert "T1=1, T2=1" in comment

    seg0, *_ = m_data.segments
    assert np.allclose(seg0["Time"], [0.0, 0.25 / 60.0, 0.5 / 60.0])
    assert seg0["Temp."][0] == pytest.approx(25.25)  # noqa: MI001
    assert np.isnan(seg0["Temp."][1])  # noqa: MI001
    assert seg0["Temp. 2"][1] == pytest.approx(26.50)  # noqa: MI001
    assert np.isnan(seg0["Temp. 2"][2])  # noqa: MI001

    fusa_path = tmp_path / "run_01.fusa"
    save_measurement_analysis(m_data, fusa_path)
    reloaded = load_fusion_measurement(fusa_path)
    assert "Temp." in reloaded.available_channels
    assert "Temp. 2" in reloaded.available_channels
    rel_seg, *_ = reloaded.segments
    assert np.allclose(rel_seg["Temp."], seg0["Temp."], equal_nan=True)
    assert np.allclose(rel_seg["Temp. 2"], seg0["Temp. 2"], equal_nan=True)


def test_import_max6675_csv_rejects_empty_and_bad_header(tmp_path: Path) -> None:
    empty = tmp_path / "empty.csv"
    empty.write_text("# only comment\n", encoding="utf-8")
    with pytest.raises(ValueError, match="не содержит заголовка"):
        import_max6675_csv(empty)

    bad = tmp_path / "bad.csv"
    bad.write_text("a,b,c\n1,2,3\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Неверный заголовок"):
        import_max6675_csv(bad)


def test_classify_segment_handles_nans_and_plotter_two_temps(
    plotter_host: QWidget,
) -> None:
    from fusion_analysis.plotter import Plotter

    t_type, label = classify_segment_thermal_type(  # noqa: PU001
        np.array([np.nan, 100.0, 200.0, np.nan])
    )
    assert t_type is ThermalType.HEAT
    assert label == "100 - 200"

    iso_type, iso_label = classify_segment_thermal_type(  # noqa: PU001
        np.array([np.nan, np.nan])
    )
    assert iso_type is ThermalType.ISOTHERMAL
    assert iso_label == "—"

    plotter = Plotter(plotter_host, scale=1.0)
    try:
        plotter.units = {"Time": "min", "Temp.": "°C", "Temp. 2": "°C"}
        seg = plotter.addSegment(
            df={
                "Time": np.array([0.0, 1.0, 2.0]),
                "Temp.": np.array([25.0, 50.0, 75.0]),
                "Temp. 2": np.array([26.0, 48.0, 70.0]),
            },
            index=0,
            thermal_type=ThermalType.HEAT,
            temp_axis="Temp.",
        )
        assert "Temp." in seg.curves
        assert "Temp. 2" in seg.curves
        assert seg.curves["Temp."].get_color() != seg.curves["Temp. 2"].get_color()
    finally:
        plotter.on_close()
