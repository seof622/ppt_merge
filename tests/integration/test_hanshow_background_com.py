"""한쇼에서 배경 변경 미리보기와 최종 SHOW를 실제 렌더링으로 비교한다."""

from dataclasses import replace
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest

from PIL import Image, ImageChops, ImageStat

from src.models.slide_model import SlideBackground
from src.ppt.hanshow_service import HanShowService
from src.ppt.slide_background import import_background_image
from src.ppt.source_validation import fingerprint
from src.ppt.thumbnail_service import ThumbnailService
from src.utils.process_utils import process_pids

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.environ.get("PPT_MERGE_HANSHOW_TESTS") == "1", "Requires HanShow 2022")
class HanShowBackgroundComTests(unittest.TestCase):
    def test_color_picture_duplicates_and_preview_match_final_show(self):
        self.assertFalse(process_pids("HShow.exe"), "Close HanShow before the COM test")
        sys.path.insert(0, str(ROOT / 'scripts/poc'))
        from hanshow_session import HanShowSession

        with tempfile.TemporaryDirectory(prefix='show-background-test-') as folder:
            root = Path(folder)
            source = root / 'source.show'
            fixture = ROOT / 'tests/fixtures/basic/A.pptx'
            existing = os.environ.get('PPT_MERGE_HANSHOW_BACKGROUND_SOURCE')
            if existing:
                shutil.copyfile(existing, source)
            else:
                with HanShowSession() as session:
                    for attempt in range(3):
                        document = session.open(fixture, with_window=True)
                        if int(document.Slides.Count) == 4:
                            session.save_sample_show(document, source)
                            session.close(document)
                            document = None
                            break
                        session.close(document)
                        document = None
                        time.sleep(.4)
                    else:
                        self.fail('HanShow did not open the fixture correctly')

            original = fingerprint(source)
            previews = ThumbnailService(root / 'cache', width=320)
            item = previews.load(source).presentation.slides[0]
            color = replace(item, background=SlideBackground(color='#F0A0C0'))
            other = replace(item, background=SlideBackground(color='#346854'))
            image = root / 'pattern.png'
            Image.new('RGB', (640, 360), '#E7D8A6').save(image)
            picture = replace(item, background=import_background_image(image, root / 'assets'))
            image.unlink()

            changed = (color, picture, other)
            rendered = [path for _, path in previews.load_background_previews(changed)]
            expected = [(240, 160, 192), (231, 216, 166), (52, 104, 84)]
            self.assertEqual(len(set(rendered)), 3)
            for path, pixel in zip(rendered, expected):
                with Image.open(path) as actual:
                    self.assertEqual(actual.convert('RGB').getpixel((300, 166)), pixel)
            enlarged = ThumbnailService(root / 'cache', width=960).load_preview(picture)
            with Image.open(enlarged) as actual:
                self.assertEqual(actual.convert('RGB').getpixel((900, 500)), expected[1])

            output = root / 'merged.show'
            service = HanShowService(work_root=root)
            selection = (item, color, picture, other, item)
            result = service.generate(service.prepare(selection, output))
            self.assertEqual(result.slide_count, len(selection))
            result_info = previews.load(output).presentation
            references = (item.thumbnail_path, *rendered, item.thumbnail_path)
            for index, (reference, slide) in enumerate(zip(references, result_info.slides), 1):
                with Image.open(reference) as x, Image.open(slide.thumbnail_path) as y:
                    rms = ImageStat.Stat(ImageChops.difference(x.convert('RGB'), y.convert('RGB'))).rms
                    self.assertLess(max(rms), 1.0, f'slide {index}: {rms}')
            single = root / 'single-background.show'
            service.generate(service.prepare((picture,), single))
            single_info = previews.load(single).presentation
            self.assertEqual(single_info.slide_count, 1)
            with Image.open(single_info.slides[0].thumbnail_path) as actual:
                self.assertEqual(actual.convert('RGB').getpixel((300, 166)), expected[1])
            self.assertEqual(fingerprint(source), original)
        self.assertFalse(process_pids('HShow.exe'))


if __name__ == '__main__':
    unittest.main()
