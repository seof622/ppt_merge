"""Opt-in native SHOW integration, using two installed HanShow templates."""

import os
from pathlib import Path
import shutil
import tempfile
import unittest

from PIL import Image, ImageChops, ImageStat

from src.ppt.hanshow_service import HanShowService
from src.ppt.errors import OperationCancelled
from src.ppt.source_validation import file_hash
from src.ppt.thumbnail_service import ThumbnailService
from src.utils.process_utils import process_pids


@unittest.skipUnless(os.environ.get("PPT_MERGE_HANSHOW_TESTS") == "1", "Requires HanShow 2022")
class HanShowIntegrationTests(unittest.TestCase):
    def test_native_show_merge_preserves_order_and_originals(self):
        templates = Path(os.environ.get("PPT_MERGE_HANSHOW_TEMPLATES", r"C:\Program Files (x86)\HNC\Office 2022\HOffice120\Bin\Resource\HShow\Style\ko-KR"))
        self.assertFalse(process_pids("HShow.exe"), "Close HanShow before the COM test")
        with tempfile.TemporaryDirectory(prefix="native-show-") as folder:
            root = Path(folder)
            a, b = root / "A.show", root / "B.show"
            shutil.copyfile(templates / "Afterimage.show", a)
            shutil.copyfile(templates / "Butterfly.show", b)
            hashes = [file_hash(path) for path in (a, b)]
            thumbnails = ThumbnailService(root / "cache", width=320)
            first = thumbnails.load(a).presentation
            second = thumbnails.load(b).presentation
            self.assertEqual((first.slide_count, second.slide_count), (15, 15))
            selection = (first.slides[1], second.slides[2], first.slides[0], second.slides[0], first.slides[1])
            self.assertTrue(Path(thumbnails.load_preview(selection[0])).is_file())
            self.assertTrue(thumbnails.load(a).cache_hit)
            service = HanShowService(work_root=root)
            output = root / "merged.show"
            plan = service.prepare(selection, output)
            result = service.generate(plan)
            self.assertEqual(result.slide_count, len(selection))
            self.assertEqual(hashes, [file_hash(path) for path in (a, b)])
            # 한쇼의 창 없는 세션은 문서를 여러 개 열면 현재 활성 문서를 렌더링할 수 있다.
            # 실제 미리보기와 동일하게 파일별 독립 세션을 사용한다.
            info = thumbnails.load(output).presentation
            self.assertEqual(info.slide_count, len(selection))
            self.assertEqual((info.width_points, info.height_points), (first.width_points, first.height_points))
            for index, (original, merged) in enumerate(zip(selection, info.slides), 1):
                with Image.open(original.thumbnail_path) as x, Image.open(merged.thumbnail_path) as y:
                    rms = ImageStat.Stat(ImageChops.difference(x.convert("RGB"), y.convert("RGB"))).rms
                    self.assertLess(max(rms), 1.0, f"slide {index}: {rms}")
            cancelled = False

            def stop_after_copy(event):
                nonlocal cancelled
                if event.stage == "copying" and event.completed == 2:
                    cancelled = True

            previous = file_hash(output)
            overwrite = service.prepare(selection, output, overwrite=True)
            with self.assertRaises(OperationCancelled):
                service.generate(overwrite, progress=stop_after_copy, cancel=lambda: cancelled)
            self.assertEqual(file_hash(output), previous)
            self.assertEqual(hashes, [file_hash(path) for path in (a, b)])
            single = root / 'single.show'
            single_plan = service.prepare(selection[:1], single)
            service.generate(single_plan)
            single_info = thumbnails.load(single).presentation
            self.assertEqual(single_info.slide_count, 1)
            with Image.open(selection[0].thumbnail_path) as x, Image.open(single_info.slides[0].thumbnail_path) as y:
                self.assertFalse(ImageChops.difference(x.convert('RGB'), y.convert('RGB')).getbbox())
            self.assertFalse(process_pids("HShow.exe"))
            self.assertFalse(process_pids("POWERPNT.EXE"))


if __name__ == "__main__":
    unittest.main()
