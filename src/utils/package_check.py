"""완성된 EXE에서 Qt·COM·캐시·생성·종료를 검증하는 개발용 진단."""
import json
from pathlib import Path
import platform
import sys
import time
from zipfile import ZipFile
import xml.etree.ElementTree as ET

from PySide6.QtCore import QObject, QTimer
from PIL import Image
from src.models.slide_model import SlideBackground
from src.ppt.background_preservation import P, R, _slide_parts, _rels_part, _part
from src.ppt.formats import presentation_mode
from src.ppt.show_background import A
from src.ppt.slide_background import import_background_image
from src.utils.process_utils import process_pids


def start_package_check(app, window, directory: Path, sources: list[Path], data_root: Path,
                        *, all_slides: bool = False, background: bool = False) -> None:
    app.setQuitOnLastWindowClosed(False)
    window._package_check = _PackageCheck(app, window, directory, sources, data_root, all_slides, background)


class _PackageCheck(QObject):
    def __init__(self, app, window, directory, sources, data_root, all_slides=False, background=False):
        super().__init__(window)
        self.app, self.window = app, window
        self.directory = directory.resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.sources = [path.resolve() for path in sources]
        self.mode = presentation_mode(self.sources[0]) if self.sources else None
        self.process_name = 'HShow.exe' if self.mode == 'show' else 'POWERPNT.EXE'
        self.program_name = '한쇼' if self.mode == 'show' else 'PowerPoint'
        self.all_slides = all_slides
        self.background = background
        self.report = {
            "frozen": bool(getattr(sys, "frozen", False)),
            "executable": sys.executable, "architecture": platform.machine(),
            "python": sys.version, "data_root": str(data_root),
            "bundle_root": getattr(sys, "_MEIPASS", ""),
            "checks": [], "passed": False,
        }
        self.started = time.monotonic()
        self.phase = "starting"
        self.error = ""
        suffix = '.show' if self.mode == 'show' else '.pptx'
        self.output = self.directory / f"package_result{suffix}"
        self.cancelled_output = self.directory / f"cancelled_result{suffix}"
        self.timer = QTimer(self)
        self.timer.setInterval(20)
        self.timer.timeout.connect(self.step)
        self.timer.start()

    def check(self, condition, message):
        if not condition:
            raise AssertionError(message)
        self.report["checks"].append(message)

    def step(self):
        try:
            self._step()
        except Exception as error:
            self.error = f"{type(error).__name__}: {error}"
            self.phase = "cleanup"
            self.window.close()

    def _step(self):
        window = self.window
        if self.phase == "cleanup":
            if not window.is_busy:
                self.finish()
            return
        if time.monotonic() - self.started > 180:
            raise TimeoutError("패키지 검증 시간 초과")
        if self.phase == "starting":
            self.check(self.report["frozen"], "실제 frozen EXE 실행")
            self.check(len(self.sources) == 2, "검증용 원본 2개")
            self.check(self.mode is not None and all(presentation_mode(p) == self.mode for p in self.sources), "동일한 작업 형식")
            self.check(not process_pids(self.process_name), f"기존 {self.program_name} 세션 없음")
            self.check(not self.output.exists() and not self.cancelled_output.exists(), "검증 결과 경로가 비어 있음")
            window.add_sources(self.sources)
            self.phase = "loading"
        elif self.phase == "loading" and not window.is_loading:
            states = list(window._sources.values())
            self.check(len(states) == 2 and all(state.status == "ready" for state in states),
                       "Qt 워커에서 두 원본 썸네일 로드")
            minimum = 1 if self.all_slides else 4
            self.check(all(state.result.presentation.slide_count >= minimum for state in states),
                       f"원본마다 {minimum}장 이상")
            self.report["source_counts"] = [state.result.presentation.slide_count for state in states]
            self.report["cache_hits"] = [state.result.cache_hit for state in states]
            self.report["cache_directories"] = [state.result.cache_directory for state in states]
            self.check(all(Path(state.result.cache_directory).is_relative_to(Path(self.report["data_root"]))
                           for state in states), "캐시를 사용자 데이터 폴더에 저장")
            self.check(not Path(self.report["data_root"]).is_relative_to(Path(self.report["bundle_root"])),
                       "사용자 데이터가 EXE 임시 압축 해제 경로 밖에 있음")
            a, b = [state.result.presentation.slides for state in states]
            self.slides = tuple(a) + tuple(b) if self.all_slides else (a[1], b[3], a[0], a[1])
            window.output_panel.add_slides(self.slides)
            if self.background:
                panel = window.output_panel
                self.check(panel.background_button.isEnabled(), "배경 변경 버튼 사용 가능")
                image = self.directory / 'test_background.png'
                Image.new('RGB', (320, 180), '#E7D8A6').save(image)
                panel.select_rows([0])
                panel._change_background(SlideBackground(color='#F0A0C0'), False)
                panel.select_rows([1])
                panel._change_background(import_background_image(image, self.directory / 'assets'), False)
                self.slides = tuple(panel.output_slides)
            self.check(window.start_generation(self.output), f"GUI에서 실제 {self.program_name} 생성 시작")
            self.phase = "generating"
        elif self.phase == "generating" and not window.is_generating:
            result = window.last_generation_result
            count = len(self.slides)
            self.check(result is not None and result.slide_count == count, f"{count}장 생성 완료")
            with ZipFile(self.output) as archive:
                xml = ET.fromstring(archive.read("ppt/presentation.xml"))
                if self.background:
                    parts = _slide_parts(archive)
                    first = ET.fromstring(archive.read(parts[0][1]))
                    color = first.find(f'{{{P}}}cSld/{{{P}}}bg/{{{P}}}bgPr/{{{A}}}solidFill/{{{A}}}srgbClr')
                    self.check(color is not None and color.get('val') == 'F0A0C0', "저장본 단색 배경 확인")
                    second = ET.fromstring(archive.read(parts[1][1]))
                    blip = second.find(f'{{{P}}}cSld/{{{P}}}bg//{{{A}}}blip')
                    self.check(blip is not None, "저장본 이미지 배경 확인")
                    rid = blip.get(f'{{{R}}}embed')
                    rels = ET.fromstring(archive.read(_rels_part(parts[1][1])))
                    rel = next((node for node in rels if node.get('Id') == rid), None)
                    self.check(rel is not None and _part(parts[1][1], rel.get('Target')) in archive.namelist(),
                               "배경 이미지 저장 확인")
            ids = xml.find("{http://schemas.openxmlformats.org/presentationml/2006/main}sldIdLst")
            self.check(len(ids) == count, f"생성 {self.output.suffix.upper()} 패키지에서 {count}장 확인")
            self.check(tuple(window.output_panel.output_slides) == self.slides, "출력 순서 유지")
            self.check(window.open_file_button.isVisible() and window.open_output_button.isVisible(),
                       "저장 결과 열기 버튼 표시")
            self.check(not process_pids(self.process_name), f"생성 후 {self.program_name} 정상 종료")
            window.resize(1000, 640)
            self.phase = "capture"
        elif self.phase == "capture":
            self.check(window.grab().save(str(self.directory / "packaged_ui.png")), "EXE 화면 캡처")
            window.output_panel.model.clear()
            window.output_panel.add_slides([self.slides[0]] * 40)
            self.check(window.start_generation(self.cancelled_output), "종료 검증용 40장 생성 시작")
            self.phase = "cancelling"
        elif self.phase == "cancelling":
            if window.progress_bar.maximum() == 40 and window.progress_bar.value() > 0:
                window.close()
                self.check("취소 중" in window.cancel_button.text(), "창 닫기 시 취소 안내 유지")
                self.phase = "closing"
            elif not window.is_generating:
                raise AssertionError("취소 전에 생성이 종료됨")
        elif self.phase == "closing" and not window.is_busy and not window.isVisible():
            self.check(not self.cancelled_output.exists(), "취소된 결과 파일 없음")
            self.check(not process_pids(self.process_name), f"취소 후 {self.program_name} 정상 종료")
            self.finish()

    def finish(self):
        self.timer.stop()
        self.report["passed"] = not bool(self.error)
        self.report["error"] = self.error
        self.report["elapsed_seconds"] = round(time.monotonic() - self.started, 3)
        self.report["live_powerpoint_pids"] = sorted(process_pids("POWERPNT.EXE"))
        self.report["live_hanshow_pids"] = sorted(process_pids("HShow.exe"))
        (self.directory / "report.json").write_text(
            json.dumps(self.report, ensure_ascii=False, indent=2), encoding="utf-8")
        self.window.close()
        self.app.exit(1 if self.error else 0)
