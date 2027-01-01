"""작업 창의 배율 조절. 원본과 결과의 썸네일 설정은 그대로 둔다."""

import re

from PySide6.QtCore import QEvent, QSettings, QSize, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QSlider, QToolButton, QWidget

from src.ui.theme import APP_STYLESHEET


def size_slide_panel(layout, scale: float, compact: bool, short: bool) -> None:
    if short:
        left, top, bottom, gap = 12, 4, 4, 4
    elif compact:
        left, top, bottom, gap = 20, 12, 12, 8
    else:
        left, top, bottom, gap = 20, 20, 16, 12
    layout.setContentsMargins(*(round(n * scale) for n in (left, top, left, bottom)))
    layout.setSpacing(round(gap * scale))


def scaled_stylesheet(scale: float) -> str:
    # 매번 기본 테마에서 계산해 확대와 축소를 반복해도 반올림 오차가 쌓이지 않는다.
    if scale == 1:
        return ""
    return re.sub(r"(\d+)px", lambda m: f"{max(1, round(int(m[1]) * scale))}px", APP_STYLESHEET)


class DisplayScale(QWidget):
    changed = Signal(int)

    def __init__(self, window, settings_path):
        super().__init__(window)
        self.settings = QSettings(str(settings_path), QSettings.Format.IniFormat)
        self._wheel_delta = 0
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        label = QLabel("화면 배율")
        label.setObjectName("mutedText")
        layout.addWidget(label)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(75, 125)
        self.slider.setSingleStep(5)
        self.slider.setPageStep(5)
        self.slider.setFixedWidth(112)
        self.slider.setTracking(False)
        self.slider.sliderMoved.connect(self._show_percent)
        self.slider.setAccessibleName("화면 배율")
        self.slider.setToolTip("화면 축소·확대 (Ctrl+마우스 휠)")
        layout.addWidget(self.slider)
        self.reset = QToolButton()
        self.reset.setToolTip("100%로 되돌리기 (Ctrl+0)")
        self.reset.setAccessibleName("화면 배율 초기화")
        self.reset.setFixedWidth(70)
        self.reset.clicked.connect(self.reset_scale)
        layout.addWidget(self.reset)
        self.slider.valueChanged.connect(self._update_scale)
        for key in ("Ctrl++", "Ctrl+="):
            QShortcut(QKeySequence(key), self, self.zoom_in)
        QShortcut(QKeySequence("Ctrl+-"), self, self.zoom_out)
        QShortcut(QKeySequence("Ctrl+0"), self, self.reset_scale)

    def showEvent(self, event):
        super().showEvent(event)
        QApplication.instance().installEventFilter(self)

    def hideEvent(self, event):
        QApplication.instance().removeEventFilter(self)
        super().hideEvent(event)

    def restore(self, size: QSize) -> None:
        # 첫 실행 시 기존 1000×640 작업 영역이 들어가는 5% 단위 배율로 시작한다.
        ratio = min(size.width() / 1000, size.height() / 640, 1)
        default = max(self.slider.minimum(), int(ratio * 20) * 5)
        value = self.settings.value("display/scale", default, type=int)
        if not self.slider.minimum() <= value <= self.slider.maximum():
            value = default
        self.slider.blockSignals(True)
        self.slider.setValue(value)
        self.slider.blockSignals(False)
        self._show_percent(value)
        if value != 100:
            self.changed.emit(value)

    def _show_percent(self, value: int) -> None:
        self.reset.setText(f"{value}%")

    def _update_scale(self, value: int) -> None:
        self._show_percent(value)
        self.changed.emit(value)
        self.settings.setValue("display/scale", value)

    def zoom_in(self):
        self.slider.setValue(self.slider.value() + 5)

    def zoom_out(self):
        self.slider.setValue(self.slider.value() - 5)

    def reset_scale(self):
        self.slider.setValue(100)

    def eventFilter(self, watched, event):
        if (event.type() == QEvent.Type.Wheel and isinstance(watched, QWidget)
                and watched.window() is self.window()):
            if event.modifiers() != Qt.KeyboardModifier.ControlModifier:
                self._wheel_delta = 0
                return False
            # 고해상도 휠의 작은 입력도 한 눈금(120)이 될 때까지 합산한다.
            self._wheel_delta += event.angleDelta().y()
            steps = int(self._wheel_delta / 120)
            self._wheel_delta -= steps * 120
            self.slider.setValue(self.slider.value() + steps * 5)
            event.accept()
            return True
        return False
