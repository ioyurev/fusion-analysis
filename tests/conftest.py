from __future__ import annotations

import gc
import sys
import traceback
from typing import TYPE_CHECKING

import pytest
from PySide6.QtWidgets import QApplication, QWidget

if TYPE_CHECKING:
    from collections.abc import Iterator
    from types import TracebackType


@pytest.fixture(scope="session", autouse=True)
def qapp() -> Iterator[QApplication]:
    """Управляет жизненным циклом QApplication и очисткой Qt до финализации Python."""
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        app = QApplication(sys.argv)
    yield app
    app.closeAllWindows()
    app.processEvents()
    gc.collect()
    app.processEvents()


@pytest.fixture(autouse=True)
def fail_on_unhandled_qt_exception() -> Iterator[list[str]]:
    """Превращает необработанные исключения внутри Qt-слотов в падение теста."""
    captured: list[str] = []
    prev_hook = sys.excepthook

    def _capture_hook(
        exc_type: type[BaseException],
        exc_value: BaseException,
        exc_tb: TracebackType | None,
    ) -> None:
        captured.append(
            "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        )

    sys.excepthook = _capture_hook
    try:
        yield captured
    finally:
        sys.excepthook = prev_hook
    if captured:
        pytest.fail("Unhandled exception inside Qt slot:\n" + "\n---\n".join(captured))


@pytest.fixture
def plotter_host(qapp: QApplication) -> Iterator[QWidget]:
    """Предоставляет изолированный QWidget-контейнер для Plotter с гарантированным удалением."""
    host = QWidget()
    yield host
    host.close()
    host.deleteLater()
    qapp.processEvents()
    gc.collect()
    qapp.processEvents()
