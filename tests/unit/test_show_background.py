"""SHOW 배경 패키지 변경 시 슬라이드별 순서, 관계, 원본 보호를 검증한다."""

from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from PIL import Image

from src.models.slide_model import SlideBackground
from src.ppt.background_preservation import CT, P, R, _slide_parts
from src.ppt.errors import GenerationError, OperationCancelled
from src.ppt.show_background import A, apply_show_backgrounds
from src.ppt.slide_background import import_background_image
from tests.unit.test_background_preservation import PICTURE, write_deck


class ShowBackgroundTests(unittest.TestCase):
    def test_changes_only_selected_backgrounds_and_reuses_embedded_image(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            target = root / 'deck.show'
            write_deck(target, [PICTURE, '', '', ''])
            original_image = root / 'picture.jpg'
            Image.new('RGB', (64, 36), '#346854').save(original_image, quality=95)
            picture = import_background_image(original_image, root / 'assets')
            color = SlideBackground(color='#F0A0C0')
            with ZipFile(target) as archive:
                unchanged = {name: archive.read(name) for name in (
                    'ppt/slides/slide10.xml', 'ppt/slides/_rels/slide10.xml.rels',
                    'ppt/presentation.xml', 'ppt/_rels/presentation.xml.rels', 'ppt/media/image1.png')}
            apply_show_backgrounds(target, {2: color, 3: picture, 4: picture})
            with ZipFile(target) as archive:
                self.assertIsNone(archive.testzip())
                self.assertEqual(len(archive.namelist()), len(set(archive.namelist())))
                for name, data in unchanged.items():
                    self.assertEqual(archive.read(name), data)
                parts = _slide_parts(archive)
                solid = ET.fromstring(archive.read(parts[1][1])).find(f'.//{{{P}}}bg/{{{P}}}bgPr/{{{A}}}solidFill/{{{A}}}srgbClr')
                self.assertEqual(solid.get('val'), 'F0A0C0')
                media_parts = [name for name in archive.namelist() if name.startswith('ppt/media/background_')]
                self.assertEqual(len(media_parts), 1)
                self.assertEqual(archive.read(media_parts[0]), Path(picture.image_path).read_bytes())
                for number in (12, 13):
                    slide = ET.fromstring(archive.read(f'ppt/slides/slide{number}.xml'))
                    blip = slide.find(f'.//{{{P}}}bg//{{{A}}}blip')
                    rid = blip.get(f'{{{R}}}embed')
                    self.assertNotEqual(rid, 'rIdBackground1')
                    rels = ET.fromstring(archive.read(f'ppt/slides/_rels/slide{number}.xml.rels'))
                    rel = next(node for node in rels if node.get('Id') == rid)
                    self.assertEqual(rel.get('Type'), R + '/image')
                    self.assertEqual(rel.get('Target'), '../media/' + Path(media_parts[0]).name)
                    self.assertTrue(slide.find(f'{{{P}}}cSld/{{{P}}}spTree') is not None)
                types = ET.fromstring(archive.read('[Content_Types].xml'))
                self.assertEqual([node.get('ContentType') for node in types.findall(f'{{{CT}}}Override')
                                  if node.get('PartName') == '/' + media_parts[0]], ['image/jpeg'])

    def test_bad_image_and_cancel_leave_package_untouched(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            target = root / 'deck.show'
            write_deck(target, ['', ''])
            image = root / 'image.png'
            Image.new('RGB', (64, 36), 'red').save(image)
            picture = import_background_image(image, root / 'assets')
            Path(picture.image_path).write_bytes(b'changed')
            original = target.read_bytes()
            color = SlideBackground(color='#102030')
            with self.assertRaises(GenerationError):
                apply_show_backgrounds(target, {1: color, 2: picture})
            self.assertEqual(target.read_bytes(), original)
            calls = 0

            def cancel():
                nonlocal calls
                calls += 1
                return calls > 6

            with self.assertRaises(OperationCancelled):
                apply_show_backgrounds(target, {1: color}, cancel)
            self.assertEqual(target.read_bytes(), original)
            self.assertFalse(list(root.glob('show-background-*.show')))
