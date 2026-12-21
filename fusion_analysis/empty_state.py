from __future__ import annotations

from pathlib import Path

from fusion_common import resolve_ui_icon
from PySide6 import QtCore, QtGui, QtWidgets


class EmptyStateWidget(QtWidgets.QWidget):
    """Экран пустого состояния вкладки анализа до открытия файла измерения."""

    open_requested = QtCore.Signal()
    import_netzsch_requested = QtCore.Signal()
    import_setaram_requested = QtCore.Signal()
    recent_selected = QtCore.Signal(str)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        outer = QtWidgets.QVBoxLayout(self)
        outer.addStretch(1)

        card = QtWidgets.QWidget()
        card.setMaximumWidth(520)
        layout = QtWidgets.QVBoxLayout(card)
        layout.setSpacing(12)

        title = QtWidgets.QLabel("<b>Нет открытого измерения</b>")
        title.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 18px;")
        layout.addWidget(title)

        hint = QtWidgets.QLabel(
            "Откройте файл измерения (.fus, .fusa, .vtaz, .tda, .fus-mdt, .fus-fmdt)\n"
            "или перетащите его прямо в это окно."
        )
        hint.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        hint.setWordWrap(True)
        layout.addWidget(hint)

        st = QtWidgets.QStyle.StandardPixmap
        ti = QtGui.QIcon.ThemeIcon
        self.btn_open = QtWidgets.QPushButton(
            resolve_ui_icon(ti.DocumentOpen, st.SP_DialogOpenButton),
            "Открыть измерение или проект...",
        )
        self.btn_open.setMinimumHeight(38)
        self.btn_open.setDefault(True)
        self.btn_open.clicked.connect(self.open_requested.emit)
        layout.addWidget(self.btn_open)

        imp_row = QtWidgets.QHBoxLayout()
        self.btn_netzsch = QtWidgets.QPushButton("Импорт Netzsch TXT")
        self.btn_setaram = QtWidgets.QPushButton("Импорт Setaram TXT")
        self.btn_netzsch.clicked.connect(self.import_netzsch_requested.emit)
        self.btn_setaram.clicked.connect(self.import_setaram_requested.emit)
        imp_row.addWidget(self.btn_netzsch)
        imp_row.addWidget(self.btn_setaram)
        layout.addLayout(imp_row)

        self.lbl_recent = QtWidgets.QLabel("<b>Недавние файлы</b>")
        self.list_recent = QtWidgets.QListWidget()
        self.list_recent.setMaximumHeight(160)
        self.list_recent.itemActivated.connect(self._on_item_activated)
        self.list_recent.itemClicked.connect(self._on_item_activated)
        layout.addWidget(self.lbl_recent)
        layout.addWidget(self.list_recent)
        self.set_recent_files([])

        center_row = QtWidgets.QHBoxLayout()
        center_row.addStretch(1)
        center_row.addWidget(card, 1)
        center_row.addStretch(1)
        outer.addLayout(center_row)
        outer.addStretch(1)

    def set_recent_files(self, paths: list[str]) -> None:
        self.list_recent.clear()
        existing = [Path(p) for p in paths if Path(p).is_file()]
        has_items = bool(existing)
        self.lbl_recent.setVisible(has_items)
        self.list_recent.setVisible(has_items)
        for p in existing:
            item = QtWidgets.QListWidgetItem(f"{p.name} — {p.parent}")
            item.setToolTip(str(p))
            item.setData(QtCore.Qt.ItemDataRole.UserRole, str(p))
            self.list_recent.addItem(item)

    def _on_item_activated(self, item: QtWidgets.QListWidgetItem) -> None:
        raw_path = item.data(QtCore.Qt.ItemDataRole.UserRole)
        if isinstance(raw_path, str) and raw_path:
            self.recent_selected.emit(raw_path)
