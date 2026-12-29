# Инструкции для Fusion Analysis

## Контроль качества и команды разработки

Все команды выполняются из корня `fusion-analysis`:

- Запуск приложения из исходников (со сплэш-экраном): `.\run.cmd` (или `uv run python -m fusion_analysis`)
- Сборка исполняемого дистрибутива PyInstaller: `.\build.cmd`
- Обязательные проверки качества:
  - `uv run ruff check . --fix`
  - `PYTHONUTF8=1 uv run mypy . --pretty`
  - `uv run vulture`
  - `uv run pytest`

## Архитектурные правила

1. **Неизменяемость сырых измерений и формат анализа `.fusa`:** Файлы сырых измерений (`.fus`, `.vtaz`, `.tda`, `.fus-mdt`, `.fus-fmdt`, `.txt`) открываются строго на чтение. Все результаты работы аналитика (сглаженные кривые любых каналов, разрезанные сегменты, сдвиги, цвета, пики, базовые линии и онсеты) сохраняются исключительно в отдельный файл анализа `.fusa`. Восстановление `analysis_state` (`Plotter.restore_analysis_state`) обязано пропускать несовместимые элементы разметки из более новых версий с предупреждением пользователю вместо падения окна, а сравнение `software_version` (`fusion_common.is_newer_version`) применяется строго к проектам `.fusa`, а не к сырым `.fus`.
2. **Многоканальное сглаживание, дифференцирование, пики и онсеты:** Инструменты «Сглаживание» (с живым предпросмотром и призрачным исходником) и «Производная» (1-го и 2-го порядка) применимы к любой выделенной кривой (включая производные; внутренние ключи `DTA`, `Temp.`, `EMF`, `Mass` отображаются в UI по-русски через `display_channel_name`). Выделение пиков и расчёт `Onset`/`End` (три шумоустойчивых метода в `onset_math.py`: `savgol`, `linear_front`, `segmented`) поддерживают живое превью, редактирование через контекстное меню, пересчёт дочерних онсетов и `Undo`/`Redo`. Логика главного окна, графиков и диалогов декомпозирована на `main_window_ui.py`, `main_window_tools.py`, `peak_onset_tools.py`, `tree_actions.py`, `session_controller.py`, `calibration_info.py`, `calibration_dialog.py`, `summary_table_dialog.py`, `peak_metrics.py`, `plot_items.py`, `peak_items.py`, `onset_item.py`, `plot_canvas.py`, `plot_preview.py`, `analysis_state.py`, `undo.py`, `max6675_importer.py`.
3. **Модуль видео-оверлея ВТА (`fusion_analysis/video_overlay/`):** Встроен как вторая вкладка главного окна («Видео-оверлей ВТА», каркас и управление: `tab_ui.py`, `tab.py`, `export_controller.py`; рендеринг: `frame_drawing.py`, `renderer.py`), автоматически подхватывает открытое и сглаженное измерение и обеспечивает нативную VFR-синхронизацию кадров и экспорт в `.mp4` и `.xlsx`.

## Ловушки среды (`Gotchas`)

- **Teardown GUI-тестов PySide6/PyQtGraph на Windows (`QT_QPA_PLATFORM=offscreen`):** без сессионной фикстуры `qapp` и `plotter_host` (`tests/conftest.py`) и явного `close()` + `deleteLater()` завершение `pytest` падает с `0xC0000409`/`0xC0000005` (`QThreadStorage`) при финализации Python; явный вызов `pg.exit()` в `atexit` запрещён (порождает `RecursionError` со встроенным `exitCleanup`).
- **Проверка видимости в offscreen-тестах Qt:** для неэкспонированных окон (`win.show()` не вызывался) `QWidget.isVisible()` возвращает `False` даже у открытых вкладок и контролов — для проверки открытой панели используйте `not widget.isHidden()`, а обновление `MySpinBox` привязывайте к `self.selector is not None`.
- **Восстановление `.venv` при `unadvertised object` на `gitflic.ru`:** сервер `gitflic.ru` может отвергать запрос старого коммита `fusion-common` из `uv.lock`. Не запускайте `uv run --no-sync --directory .` при отсутствующем `.venv` (создаст пустой каталог без пакетов); восстанавливайте окружение через `uv sync --frozen` с одноразовой подменой URL только на время команды (`GIT_CONFIG_COUNT=1`, `GIT_CONFIG_KEY_0=url.https://github.com/ioyurev/fusion-common.git.insteadOf`, `GIT_CONFIG_VALUE_0=ssh://git@gitflic.ru/i-o-yurev/fusion-common.git`).
- **Контрольная сборка перед релизом и исключение `mypy`/`librt`:** `hook-pydantic` в PyInstaller подтягивает `pydantic.mypy` вместе со связкой `mypy`/`librt`/`ast_serialize` из dev-окружения, поэтому в `build.cmd` и `.github/workflows/release.yml` обязательно сохраняйте `--exclude-module mypy --exclude-module librt`. До постановки тегов `v*` выполняйте полную контрольную сборку в изолированную временную папку (`fusion-splash`, `pyinstaller`, `pyi-set_version`, `fusion-docs`, `zip-dist`, `installer`) и дымовой запуск `.exe` с `QT_QPA_PLATFORM=offscreen` и отдельным `APPDATA` (проверяя отсутствие `_internal/mypy`, `_internal/librt` и ошибок в логе).
- **Перехват исключений в Qt-слотах и чистые конструкторы виджетов:** необработанные исключения внутри Qt-слотов не валят `pytest` без перехвата `sys.excepthook` — сохраняйте `autouse`-фикстуру `fail_on_unhandled_qt_exception` в `tests/conftest.py`. В `__init__` не публикуйте `self` во внешние виджеты (например, `spinbox.selector = self`) до создания всех атрибутов и оборачивайте `setRange`/`setValue` в `blockSignals(True)`.
