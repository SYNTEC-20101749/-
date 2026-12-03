from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Optional

from PyQt5.QtCore import QSettings
from PyQt5.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)


AUTO_FILL_SETTING = "tripSubsidy/autoFillEnabled"
WORKDAY_AMOUNT_SETTING = "tripSubsidy/workdayAmount"
HOLIDAY_AMOUNT_SETTING = "tripSubsidy/holidayAmount"
MAX_SUBSIDY_AMOUNT = 999999.99


def _read_amount(settings: QSettings, key: str, default: float) -> float:
    try:
        amount = float(settings.value(key, default))
    except (TypeError, ValueError):
        return default
    if not isfinite(amount) or not 0 <= amount <= MAX_SUBSIDY_AMOUNT:
        return default
    return round(amount, 2)


@dataclass(frozen=True)
class TripSubsidySettings:
    auto_fill_enabled: bool = True
    workday_amount: float = 250.0
    holiday_amount: float = 600.0

    @classmethod
    def load(cls, settings: QSettings) -> TripSubsidySettings:
        value = settings.value(AUTO_FILL_SETTING, True)
        enabled = str(value).strip().lower() in {"1", "true", "yes", "on"}
        return cls(
            auto_fill_enabled=enabled,
            workday_amount=_read_amount(settings, WORKDAY_AMOUNT_SETTING, 250.0),
            holiday_amount=_read_amount(settings, HOLIDAY_AMOUNT_SETTING, 600.0),
        )

    def save(self, settings: QSettings) -> None:
        settings.setValue(AUTO_FILL_SETTING, self.auto_fill_enabled)
        settings.setValue(WORKDAY_AMOUNT_SETTING, self.workday_amount)
        settings.setValue(HOLIDAY_AMOUNT_SETTING, self.holiday_amount)
        settings.sync()

    def amount_for_day_type(self, day_type: str) -> float:
        if not self.auto_fill_enabled:
            return 0.0
        return {"平日": self.workday_amount, "假日": self.holiday_amount}.get(day_type, 0.0)


class TripSubsidySettingsDialog(QDialog):
    def __init__(self, values: TripSubsidySettings, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("补贴金额设定")
        self.setModal(True)
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        self.auto_fill_checkbox = QCheckBox("自动填入出差补贴金额")
        self.auto_fill_checkbox.setChecked(values.auto_fill_enabled)
        layout.addWidget(self.auto_fill_checkbox)

        description = QLabel("未勾选时，默认补贴为0；勾选后，按下方金额自动填写。")
        description.setWordWrap(True)
        layout.addWidget(description)

        self.workday_amount_input = QDoubleSpinBox()
        self.holiday_amount_input = QDoubleSpinBox()
        for input_box, amount in (
            (self.workday_amount_input, values.workday_amount),
            (self.holiday_amount_input, values.holiday_amount),
        ):
            input_box.setDecimals(2)
            input_box.setRange(0, MAX_SUBSIDY_AMOUNT)
            input_box.setSuffix(" 元")
            input_box.setButtonSymbols(QDoubleSpinBox.NoButtons)
            input_box.setKeyboardTracking(False)
            input_box.setMinimumWidth(180)
            input_box.setStyleSheet(
                "QDoubleSpinBox { min-height: 38px; padding: 0 12px; border: 1px solid #d4c7b6; "
                "border-radius: 12px; background: #fffdf9; }"
                "QDoubleSpinBox:disabled { color: #9a8e7f; background: #f0e9df; }"
            )
            input_box.setValue(amount)
            input_box.setEnabled(values.auto_fill_enabled)
            self.auto_fill_checkbox.toggled.connect(input_box.setEnabled)
        form = QFormLayout()
        form.setSpacing(12)
        form.addRow("工作日补贴：", self.workday_amount_input)
        form.addRow("假日补贴：", self.holiday_amount_input)
        layout.addLayout(form)

        note = QLabel("保存后记忆本次设置，并更新尚未手动修改的补贴；已手动填写的金额保留。")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText("保存")
        self.buttons.button(QDialogButtonBox.Cancel).setText("取消")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def values(self) -> TripSubsidySettings:
        # 即使金额输入框尚未失焦，保存也采用当前输入。
        self.workday_amount_input.interpretText()
        self.holiday_amount_input.interpretText()
        return TripSubsidySettings(
            auto_fill_enabled=self.auto_fill_checkbox.isChecked(),
            workday_amount=self.workday_amount_input.value(),
            holiday_amount=self.holiday_amount_input.value(),
        )