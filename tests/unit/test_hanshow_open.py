"""한쇼 시작 시 잘못 반환된 빈 문서를 캐시에 올리지 않는다."""

from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from src.ppt.hanshow_manager import HanShowManager
from src.ppt.errors import PresentationOpenError
from tests.unit.test_generation_service import write_deck


class HanShowOpenTests(unittest.TestCase):
    def test_retry_when_hanshow_returns_blank(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'native.show'
            write_deck(path)
            wrong = SimpleNamespace(Slides=SimpleNamespace(Count=1), FullName='', Close=Mock())
            right = SimpleNamespace(Slides=SimpleNamespace(Count=3), FullName=str(path), Close=Mock())
            manager = HanShowManager()
            manager._thread_id = threading.get_ident()
            open_document = Mock(side_effect=[wrong, right])
            window = object()
            manager._app = SimpleNamespace(IsExistReadPassword=Mock(return_value=False),
                                           Presentations=SimpleNamespace(Open=open_document), ActiveWindow=window)
            with patch('src.ppt.hanshow_manager.time.sleep'):
                self.assertIs(manager._open(path), right)
            wrong.Close.assert_called_once()
            self.assertEqual([call.args[-1] for call in open_document.call_args_list], [0, -1])
            self.assertIs(manager._windows[path], window)
            self.assertIs(manager._documents[path], right)

    def test_refuse_if_all_attempts_return_incorrect_slide_count(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'native.show'
            write_deck(path)
            wrong = SimpleNamespace(Slides=SimpleNamespace(Count=1), FullName='', Close=Mock())
            manager = HanShowManager()
            manager._thread_id = threading.get_ident()
            manager._app = SimpleNamespace(IsExistReadPassword=Mock(return_value=False),
                                           Presentations=SimpleNamespace(Open=Mock(return_value=wrong)))
            with patch('src.ppt.hanshow_manager.time.sleep'), self.assertRaises(PresentationOpenError):
                manager._open(path)
            self.assertFalse(manager._documents)
            self.assertEqual(wrong.Close.call_count, 3)

    def test_single_slide_requires_matching_file_path(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'one.show'
            write_deck(path, ids=(256,))
            wrong = SimpleNamespace(Slides=SimpleNamespace(Count=1), FullName='', Close=Mock())
            right = SimpleNamespace(Slides=SimpleNamespace(Count=1), FullName=str(path), Close=Mock())
            manager = HanShowManager()
            manager._thread_id = threading.get_ident()
            open_document = Mock(side_effect=[wrong, right])
            manager._app = SimpleNamespace(IsExistReadPassword=Mock(return_value=False),
                                           Presentations=SimpleNamespace(Open=open_document), ActiveWindow=object())
            with patch('src.ppt.hanshow_manager.time.sleep'):
                self.assertIs(manager._open(path), right)
            wrong.Close.assert_called_once()
            self.assertEqual([call.args[-1] for call in open_document.call_args_list], [-1, -1])
