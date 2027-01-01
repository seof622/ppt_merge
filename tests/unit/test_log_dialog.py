"""오류 기록의 필터링과 작업 창에서의 조회를 검사한다."""

import logging
import unittest
from unittest.mock import patch

import test_ui as fixture
from src.utils.logger import recent_logs


class LogDialogTests(unittest.TestCase):
    setUpClass = classmethod(fixture.UiTests.setUpClass.__func__)
    setUp = fixture.UiTests.setUp
    tearDown = fixture.UiTests.tearDown
    load = fixture.UiTests.load

    def test_failed_source_opens_latest_error_and_copies_only_selected_record(self):
        directory = self.root / "logs"
        directory.mkdir()
        path = directory / "app.log"
        path.write_text("2027-01-01 12:00:00,000 INFO ppt_merge.app 앱 시작\n"
                        "2027-01-01 12:00:01,000 WARNING ppt_merge.worker 이전 경고\n", encoding="utf-8")
        logger = logging.getLogger("ppt_merge")
        handler = logging.FileHandler(path, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        logger.addHandler(handler)
        try:
            source = self.root / "failed.pptx"
            source.write_bytes(b"fake")
            self.load(source)
        finally:
            logger.removeHandler(handler)
            handler.close()
        window = self.window
        self.assertIn("•", window.log_button.text())
        window.log_button.click()
        dialog = window._log_dialog
        self.assertTrue(dialog.isVisible())
        self.assertEqual(window.log_button.text(), "오류 로그")
        self.assertEqual(dialog.records.topLevelItemCount(), 2)
        detail = dialog.detail.toPlainText()
        self.assertIn("failed.pptx", detail)
        self.assertIn("Traceback", detail)
        self.assertNotIn("이전 경고", detail)
        dialog.records.setCurrentItem(dialog.records.topLevelItem(1))
        with patch("src.ui.log_dialog.QApplication.clipboard") as clipboard:
            dialog.copy.click()
            clipboard.return_value.setText.assert_called_once_with(
                "2027-01-01 12:00:01,000 WARNING ppt_merge.worker 이전 경고")
        dialog.mode.setCurrentIndex(1)
        self.assertEqual(dialog.records.topLevelItemCount(), 3)

    def test_refresh_empty_startup_and_read_failure(self):
        self.window.log_button.click()
        dialog = self.window._log_dialog
        self.assertTrue(dialog.empty.isVisible())
        self.assertFalse(dialog.copy.isEnabled())
        self.assertFalse(dialog.folder.isEnabled())
        directory = self.root / "logs"
        directory.mkdir()
        (directory / "launcher.log").write_text("Traceback\n시작 오류\n", encoding="utf-8")
        dialog.mode.setCurrentIndex(2)
        self.assertEqual(dialog.detail.toPlainText(), "Traceback\n시작 오류")
        self.assertTrue(dialog.folder.isEnabled())
        with patch("src.ui.log_dialog.recent_logs", side_effect=PermissionError):
            dialog.refresh()
        self.assertIn("읽을 수 없습니다", dialog.empty.text())
        self.assertFalse(dialog.copy.isEnabled())
        self.assertFalse(dialog.detail.toPlainText())
        dialog.close()
        (directory / "app.log").write_text("2027-01-01 13:03:00,000 ERROR ppt_merge.app 새 오류\n",
                                           encoding="utf-8")
        self.window.log_button.click()
        self.assertIs(self.window._log_dialog, dialog)
        self.assertIn("새 오류", dialog.detail.toPlainText())

    def test_read_limits_keep_newest_complete_records(self):
        path = self.root / "app.log"
        path.write_text("이전 내용" * 70000 + "\n" + "".join(
            f"2027-01-01 12:00:00,000 WARNING ppt_merge.worker 경고 {i}\n" for i in range(305)),
            encoding="utf-8")
        entries, limited = recent_logs(self.root, "errors")
        self.assertTrue(limited)
        self.assertEqual(len(entries), 300)
        self.assertEqual(entries[0].message, "경고 304")
        self.assertEqual(entries[-1].message, "경고 5")
