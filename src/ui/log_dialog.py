"""최근 실행 기록을 선택하고 필요한 항목만 복사하는 창."""

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QHeaderView, QLabel,
                               QPlainTextEdit, QPushButton, QTabBar, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from src.ui.icons import icon
from src.ui.theme import BADGE_TEXT, MUTED
from src.utils.logger import recent_logs


class LogDialog(QDialog):
    def __init__(self, directory: Path, parent: QWidget):
        super().__init__(parent)
        self.directory = directory
        self.setWindowTitle("실행 로그 · PPT Merge")
        self.resize(QSize(820, 540).boundedTo(parent.size() - QSize(48, 64)))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        tools = QHBoxLayout()
        self.mode = QTabBar()
        self.mode.setAccessibleName("기록 종류")
        for label, key in (("오류 및 경고", "errors"), ("전체 실행 기록", "all"), ("시작 로그", "startup")):
            self.mode.setTabData(self.mode.addTab(label), key)
        tools.addWidget(self.mode)
        tools.addStretch()
        self.summary = QLabel()
        self.summary.setObjectName("mutedText")
        tools.addWidget(self.summary)
        refresh = QPushButton(icon("reload"), "새로고침")
        refresh.clicked.connect(self.refresh)
        tools.addWidget(refresh)
        layout.addLayout(tools)
        self.records = QTreeWidget()
        self.records.setAccessibleName("최근 기록")
        self.records.setHeaderLabels(["발생 시각", "유형", "내용"])
        self.records.setRootIsDecorated(False)
        self.records.header().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.records.header().setSectionsMovable(False)
        self.records.setUniformRowHeights(True)
        self.records.setTextElideMode(Qt.TextElideMode.ElideRight)
        for column in (0, 1):
            self.records.header().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.records.currentItemChanged.connect(self._show_detail)
        layout.addWidget(self.records, 1)
        self.empty = QLabel()
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setObjectName("mutedText")
        layout.addWidget(self.empty, 1)
        self.detail_title = QLabel("선택한 기록의 상세 내용")
        self.detail_title.setObjectName("subsectionTitle")
        layout.addWidget(self.detail_title)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setAccessibleName("상세 기록")
        layout.addWidget(self.detail, 1)
        footer = QHBoxLayout()
        self.folder = QPushButton(icon("folder"), "로그 폴더 열기")
        self.folder.clicked.connect(self._open_folder)
        footer.addWidget(self.folder)
        footer.addStretch()
        self.copy = QPushButton("기록 복사")
        self.copy.setToolTip("선택한 기록에는 파일 이름과 경로가 포함될 수 있습니다.")
        self.copy.clicked.connect(self._copy)
        footer.addWidget(self.copy)
        close = QPushButton("닫기")
        close.clicked.connect(self.close)
        footer.addWidget(close)
        layout.addLayout(footer)
        self.mode.currentChanged.connect(self.refresh)

    def show_errors(self) -> None:
        if self.mode.currentIndex() == 0:
            self.refresh()
        else:
            self.mode.setCurrentIndex(0)
        self.show()
        self.raise_()
        self.activateWindow()

    def refresh(self) -> None:
        mode = self.mode.tabData(self.mode.currentIndex())
        self.records.clear()
        self.records.hide()
        self.detail_title.hide()
        self.detail.hide()
        self.empty.show()
        self.detail.clear()
        self.copy.setEnabled(False)
        self.copy.setText("기록 복사")
        self.folder.setEnabled(False)
        try:
            self.folder.setEnabled(self.directory.is_dir())
            entries, limited = recent_logs(self.directory, mode)
        except OSError:
            self.summary.setText("읽기 실패")
            self.empty.setText("로그 파일을 읽을 수 없습니다. 파일 접근 권한을 확인하세요.")
            return
        title = "launcher.log" if mode == "startup" else f"app.log · {len(entries)}건"
        self.summary.setText(title + (" · 최근 일부만 표시" if limited else ""))
        if not entries:
            self.empty.setText("최근 기록에 오류나 경고가 없습니다." if mode == "errors"
                               else "표시할 기록이 없습니다.")
            return
        self.empty.hide()
        self.detail.show()
        if mode == "startup":
            self.detail.setPlainText(entries[0].detail)
            self.detail.verticalScrollBar().setValue(self.detail.verticalScrollBar().maximum())
            self.copy.setText("시작 로그 복사")
            self.copy.setEnabled(True)
            return
        self.records.show()
        self.detail_title.show()
        labels = {"WARNING": "경고", "ERROR": "오류", "CRITICAL": "심각", "INFO": "정보", "DEBUG": "디버그"}
        for entry in entries:
            item = QTreeWidgetItem([entry.time, labels[entry.level], entry.message])
            item.setData(0, Qt.ItemDataRole.UserRole, entry.detail)
            item.setForeground(1, QColor(MUTED if entry.level in ("INFO", "DEBUG") else BADGE_TEXT))
            self.records.addTopLevelItem(item)
        self.records.setCurrentItem(self.records.topLevelItem(0))

    def _show_detail(self, item, previous) -> None:
        text = item.data(0, Qt.ItemDataRole.UserRole) if item else ""
        self.detail.setPlainText(text)
        self.copy.setText("기록 복사")
        self.copy.setEnabled(bool(text))

    def _copy(self) -> None:
        QApplication.clipboard().setText(self.detail.toPlainText())
        self.copy.setText("복사 완료")

    def _open_folder(self) -> None:
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.directory))):
            self.summary.setText("폴더를 열지 못했습니다.")
