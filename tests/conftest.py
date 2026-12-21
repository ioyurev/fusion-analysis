from __future__ import annotations

import gc
import sys
from typing import TYPE_CHECKING

import pytest
from PySide6.QtWidgets import QApplication, QWidget

if TYPE_CHECKING:
    from collections.abc import Iterator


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
