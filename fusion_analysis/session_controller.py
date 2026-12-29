from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from fusion_common import is_newer_version
from loguru import logger as log
from PySide6 import QtWidgets

from fusion_analysis.calibration_info import (
    TemperatureTractSummary,
    extract_temperature_tract_summary,
    format_tract_html_suffix,
)
from fusion_analysis.config import (
    DEFAULT_CONFIG_PATH,
    get_last_dir,
    record_recent_file,
    set_last_dir,
    write_config,
)
from fusion_analysis.config_window import ConfigWindow
from fusion_analysis.custom_widgets import ask_mass, layoutSetEnabled
from fusion_analysis.helpers import error_message, warning_message
from fusion_analysis.importers import (
    ImportSource,
    import_netzsch_txt,
    import_setaram_txt,
    load_fusion_measurement,
    pick_open_measurement_path,
    pick_save_fusa_path,
    save_measurement_analysis,
)
from fusion_analysis.max6675_importer import import_max6675_csv
from fusion_analysis.measurement_data import (
    classify_segment_thermal_type,
    display_channel_name,
)
from fusion_analysis.plot_canvas import set_combobox_channel_key
from fusion_analysis.version import VERSION

if TYPE_CHECKING:
    from typing import Any

    from fusion_analysis.main_window import MainWindow


def format_passport_html(
    info: dict[str, Any],
    tract: TemperatureTractSummary | None = None,
) -> str:
    """Форматирует карточку паспорта, выводя только заполненные поля."""
    mass = info.get("sample_mass_mg")
    fields = [
        ("Образец", str(info.get("sample") or "").strip()),
        ("Прибор", str(info.get("instrument") or "").strip()),
        ("Масса", f"{mass} мг" if mass else ""),
        ("Тигель", str(info.get("crucible") or "").strip()),
        ("Атмосфера", str(info.get("atmosphere") or "").strip()),
        ("Оператор", str(info.get("operator") or "").strip()),
    ]
    parts = [
        f'<span style="color:#64748B;">{label}:</span> <b>{val}</b>'
        for label, val in fields
        if val
    ]
    if tract is not None:
        parts.append(format_tract_html_suffix(tract))
    return "<br>".join(parts) if parts else "Паспорт не заполнен"


def confirm_save_if_dirty(win: MainWindow, action_label: str) -> bool:
    if not win.measurement_is_opened or not win.dirty:
        return True
    box = QtWidgets.QMessageBox(win)
    box.setIcon(QtWidgets.QMessageBox.Icon.Question)
    box.setWindowTitle("Несохранённые изменения")
    box.setText(
        f"Есть несохранённые изменения анализа.\n"
        f"Сохранить их перед тем, как {action_label}?"
    )
    btn_save = box.addButton("Сохранить", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
    btn_discard = box.addButton(
        "Не сохранять", QtWidgets.QMessageBox.ButtonRole.DestructiveRole
    )
    box.addButton("Отмена", QtWidgets.QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(btn_save)
    box.exec()
    clicked = box.clickedButton()
    if clicked == btn_save:
        save_analysis(win, save_as=False)
        return not win.dirty
    return clicked == btn_discard


def save_analysis(win: MainWindow, *, save_as: bool = False) -> None:
    if not win.measurement_is_opened:
        return
    win.measurement_data.analysis_state.update(win.plotter.export_analysis_state())
    if not save_as and win.current_fusa_path is not None:
        target: Path | None = win.current_fusa_path
    else:
        target = pick_save_fusa_path(
            source_path=win.current_fusa_path or win.measurement_data.source_path,
            parent=win,
            start_dir=get_last_dir(win.config, "save_fusa"),
        )
    if target is None:
        return
    try:
        saved = save_measurement_analysis(win.measurement_data, target)
        win.current_fusa_path = saved
        set_last_dir(win.config, "save_fusa", saved)
        record_recent_file(win.config, saved)
        write_config(win.config)
        win.empty_state.set_recent_files(win.config.recent_files)
        win.set_dirty(False)
        log.bind(
            target_path=str(saved),
            source_path=(
                str(win.measurement_data.source_path)
                if win.measurement_data.source_path is not None
                else None
            ),
            segments=len(win.plotter.segments_dta),
            smoothing_windows=dict(win.measurement_data.smoothing_windows),
        ).info("Saved analysis project (.fusa)")
        win.statusBar().showMessage(f"Проект анализа сохранён в {saved.name}", 5000)
    except Exception as exc:  # noqa: BLE001
        error_message(f"Не удалось сохранить анализ (.fusa): {exc}")
        log.opt(exception=True).bind(target_path=str(target), error=repr(exc)).error(
            "Failed to save .fusa"
        )


def close_measurement_internal(win: MainWindow) -> None:
    closed_path = (
        str(win.measurement_data.source_path)
        if win.measurement_is_opened and win.measurement_data.source_path is not None
        else None
    )
    win.comboboxes_is_set = False
    win.split_prev_xaxis = None
    win.editing_peak = None
    win.editing_onset = None
    win.tab_widget.setVisible(False)
    win.action_open.setEnabled(True)
    win.action_save.setEnabled(False)
    win.action_save_analysis.setEnabled(False)
    win.action_summary_table.setEnabled(False)
    win.action_close.setEnabled(False)
    win.on_pick_segment(False)
    win.on_pick_peak(False)
    win.list_segments.clear()
    win.menu_import.setEnabled(True)
    win.treewidget_segments.clear()
    win.measurement_is_opened = False
    win.current_fusa_path = None
    win.base_window_title = "Fusion Analysis"
    win.undo_stack.clear()
    win.sync_undo_actions()
    win.set_dirty(False)
    layoutSetEnabled(win.leftpanel, False)
    win.combobox_xaxis.clear()
    if win.peak_inspector is not None:
        win.peak_inspector.close()
    if win.tract_dialog is not None:
        win.tract_dialog.close()
    win.tract_summary = None
    win.btn_tract_details.setEnabled(False)
    win.plotter.on_close()
    win.checkbox_exo_up.setVisible(False)
    win.lbl_passport.setText("Паспорт: файл не открыт")
    win.plot_stack.setCurrentIndex(0)
    win.empty_state.set_recent_files(win.config.recent_files)
    log.bind(path=closed_path).info("Closed measurement")


def open_measurement_path(
    win: MainWindow,
    path: Path,
    source: ImportSource = ImportSource.FUSION,
) -> None:
    if not path.is_file():
        warning_message(f"Файл не найден:\n{path}")
        return
    try:
        if source is ImportSource.FUSION:
            new_data = load_fusion_measurement(path)
            set_last_dir(win.config, "open_measurement", path)
            record_recent_file(win.config, path)
        elif source is ImportSource.NETZSCH:
            new_data = import_netzsch_txt(path)
            set_last_dir(win.config, "import_txt", path)
        elif source is ImportSource.MAX6675:
            new_data = import_max6675_csv(path)
            set_last_dir(win.config, "import_txt", path)
        else:
            mass_val = ask_mass(win)
            if mass_val is None:
                return
            new_data = import_setaram_txt(path, startmass=mass_val)
            set_last_dir(win.config, "import_txt", path)
        write_config(win.config)
        win.empty_state.set_recent_files(win.config.recent_files)
    except Exception as exc:  # noqa: BLE001
        error_message(f"Не удалось открыть измерение: {exc}")
        log.opt(exception=True).bind(
            path=str(path), source=str(source), error=repr(exc)
        ).error("Failed to open measurement")
        return
    if win.measurement_is_opened:
        close_measurement_internal(win)
    win.measurement_data = new_data
    log.bind(path=str(path), source=str(source)).info("Measurement opened")
    try:
        init_measurement(win)
    except Exception as exc:  # noqa: BLE001
        close_measurement_internal(win)
        error_message(f"Не удалось отобразить измерение: {exc}")
        log.opt(exception=True).bind(
            path=str(path), source=str(source), error=repr(exc)
        ).error("Failed to initialize measurement UI")


def open_measurement(
    win: MainWindow,
    source: ImportSource = ImportSource.FUSION,
) -> None:
    if not confirm_save_if_dirty(win, "открыть другой файл"):
        return
    path: Path | None = None
    if source is ImportSource.FUSION:
        path = pick_open_measurement_path(
            win, start_dir=get_last_dir(win.config, "open_measurement")
        )
    elif source is ImportSource.MAX6675:
        file_name, _ = QtWidgets.QFileDialog.getOpenFileName(  # noqa: PU001
            win,
            "Открыть CSV-лог MAX6675",
            get_last_dir(win.config, "import_txt"),
            "CSV-файлы (*.csv);;Все файлы (*)",
        )
        if file_name:
            path = Path(file_name)
    else:
        file_name, _ = QtWidgets.QFileDialog.getOpenFileName(  # noqa: PU001
            win,
            "Открыть текстовый файл",
            get_last_dir(win.config, "import_txt"),
            "Текстовые файлы (*.txt);;Все файлы (*)",
        )
        if file_name:
            path = Path(file_name)
    if path is not None:
        open_measurement_path(win, path, source=source)


def open_config_dialog(win: MainWindow) -> None:
    c = ConfigWindow(win.config, parent=win)
    result = c.exec()
    if result == QtWidgets.QDialog.DialogCode.Accepted and c.changes_are_made:
        win.config = c.config
        win.plotter.config = win.config.Plotter
        win.plotter.apply_antialias(win.config.Plotter.antialias)
        write_config(win.config)
        log.bind(
            config_path=str(DEFAULT_CONFIG_PATH),
            **win.config.model_dump(mode="json"),
        ).info("Updated analysis configuration from Settings dialog")


def init_measurement(win: MainWindow) -> None:
    string = "Temp." if win.measurement_data.has_tempdata else "EMF"
    xaxes = ["Time", *win.measurement_data.available_channels]
    seen_x: set[str] = set()
    for header in xaxes:
        if header not in seen_x:
            seen_x.add(header)
            win.combobox_xaxis.addItem(display_channel_name(header), header)

    primary_y = (
        "DTA"
        if "DTA" in win.measurement_data.available_channels
        else win.measurement_data.available_channels[0]  # noqa: MI001
    )
    set_combobox_channel_key(win.combobox_xaxis, "Time")
    win.combobox_derivative_order.setEnabled(True)
    win.update_selector_labels("Time")
    info = win.measurement_data.info
    smp = info.get("sample") or "—"
    op = info.get("operator") or "—"
    inst = info.get("instrument") or "—"
    mass = info.get("sample_mass_mg")
    cruc = info.get("crucible") or "—"
    atm = info.get("atmosphere") or "—"
    import numpy as np

    temp_vals = (
        np.concatenate(
            [seg[string] for seg in win.measurement_data.segments if string in seg]
        )
        if any(string in seg for seg in win.measurement_data.segments)
        else None
    )
    win.tract_summary = extract_temperature_tract_summary(
        win.measurement_data.record, temp_values=temp_vals
    )
    win.lbl_passport.setText(format_passport_html(info, tract=win.tract_summary))
    win.btn_tract_details.setEnabled(True)
    if win.tract_dialog is not None and not win.tract_dialog.isHidden():
        win.tract_dialog.set_summary(win.tract_summary)
    points_total = sum(
        len(seg.get("Time", [])) for seg in win.measurement_data.segments
    )
    log.bind(
        path=(
            str(win.measurement_data.source_path)
            if win.measurement_data.source_path is not None
            else None
        ),
        source_format=(
            win.measurement_data.record.source_format
            if win.measurement_data.record is not None
            else None
        ),
        sample=smp,
        operator=op,
        instrument=inst,
        sample_mass_mg=mass,
        crucible=cruc,
        atmosphere=atm,
        exo=win.measurement_data.exo,
        has_massdata=win.measurement_data.has_massdata,
        has_tempdata=win.measurement_data.has_tempdata,
        channels=list(win.measurement_data.available_channels),
        units=dict(win.measurement_data.units),
        segments=len(win.measurement_data.segments),
        points_total=points_total,
        smoothing_windows=dict(win.measurement_data.smoothing_windows),
    ).info("Initialized measurement in curve analysis tab")
    win.base_window_title = f"Fusion Analysis — {smp}"
    src_p = win.measurement_data.source_path
    win.current_fusa_path = (
        src_p if (src_p is not None and src_p.suffix.lower() == ".fusa") else None
    )
    win.set_dirty(False)
    win.plotter.deriv_channel = str(
        win.measurement_data.analysis_state.get("deriv_channel", primary_y)
    )

    win.comboboxes_is_set = True
    layoutSetEnabled(win.leftpanel, True)

    artists = []
    for index, df in enumerate(win.measurement_data.segments):
        thermal_type, _ = classify_segment_thermal_type(df[string])  # noqa: PU001
        artist = win.plotter.addSegment(
            df=df, index=index, thermal_type=thermal_type, temp_axis=string
        )
        if win.measurement_data.has_tempdata:
            for ch_name, c_seg in artist.curves.items():
                if ch_name.lower().startswith("emf"):
                    c_seg.set_visible(False)
        artists.append(artist)
    win.treewidget_handler.init(artists, has_massdata=win.measurement_data.has_massdata)

    has_dta = "DTA" in win.measurement_data.available_channels
    win.plotter.units = win.measurement_data.units
    win.plotter.measurement_exo = win.measurement_data.exo
    win.plotter.sample_mass_mg = win.measurement_data.info.get("sample_mass_mg")
    win.checkbox_exo_up.setVisible(has_dta)
    win.checkbox_exo_up.blockSignals(True)
    win.checkbox_exo_up.setChecked(win.measurement_data.exo == 1)
    win.checkbox_exo_up.blockSignals(False)
    win.plotter.plot(
        win.plotter.getCurrentXaxis(),
        primary_y,
        has_massdata=win.measurement_data.has_massdata,
        has_tempdata=win.measurement_data.has_tempdata,
    )
    if has_dta:
        win.plotter.set_exo()
    win.plotter.set_visible(True)
    win.measurement_is_opened = True

    is_fusa_project = bool(win.measurement_data.analysis_state) or (
        win.measurement_data.source_path is not None
        and win.measurement_data.source_path.suffix.lower() == ".fusa"
    )
    file_sw = str(win.measurement_data.info.get("software_version") or "").strip()
    is_newer_fusa = bool(
        is_fusa_project and file_sw and is_newer_version(file_sw, VERSION)
    )
    if win.measurement_data.analysis_state:
        restore_warnings = win.plotter.restore_analysis_state(
            win.measurement_data.analysis_state
        )
        win.refresh_segments_tree()
        if restore_warnings:
            if is_newer_fusa:
                header = (
                    f"Файл анализа создан в более новой версии Fusion Analysis "
                    f"(v{file_sw.lstrip('v')}; текущая версия v{VERSION}). "
                    "Часть разметки не удалось восстановить — обновите программу до последней версии:"
                )
            else:
                header = "Часть разметки анализа не удалось восстановить:"
            details = "\n".join(f"• {msg}" for msg in restore_warnings[:10])
            if len(restore_warnings) > 10:
                details += f"\n• ... и ещё {len(restore_warnings) - 10}"
            log.bind(
                file_software_version=file_sw,
                current_version=VERSION,
                warnings_count=len(restore_warnings),
            ).warning("Partial restore of .fusa analysis_state")
            warning_message(f"{header}\n\n{details}")
        elif is_newer_fusa:
            log.bind(
                file_software_version=file_sw,
                current_version=VERSION,
            ).warning("Opened .fusa created by a newer Fusion Analysis version")
    elif is_newer_fusa:
        log.bind(
            file_software_version=file_sw,
            current_version=VERSION,
        ).warning("Opened .fusa created by a newer Fusion Analysis version")

    win.action_open.setEnabled(True)
    win.action_save.setEnabled(True)
    win.action_save_analysis.setEnabled(True)
    win.action_summary_table.setEnabled(True)
    win.action_close.setEnabled(True)
    win.on_pick_segment(False)
    win.on_pick_peak(False)
    win.menu_import.setEnabled(True)
    win.plot_stack.setCurrentIndex(1)
    win.undo_stack.clear()
    win.sync_undo_actions()
    win.set_dirty(False)
    if win.measurement_data.record is not None:
        win.video_overlay_tab.set_loaded_record(win.measurement_data.record)
