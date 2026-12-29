"""한쇼의 네이티브 COM 엔진으로 SHOW를 읽고 복사한다."""

from __future__ import annotations

from collections.abc import Callable
import gc
import logging
from pathlib import Path
import shutil
import threading
import time
from typing import Any
from zipfile import BadZipFile, ZipFile
import xml.etree.ElementTree as ET

from src.models.presentation_model import PresentationInfo
from src.models.slide_model import SlideBackground, SlideItem
from src.ppt.errors import (CancelCallback, GenerationError, PowerPointBusyError,
                            PowerPointError, PresentationOpenError, SourceChangedError,
                            ThumbnailError, check_cancel)
from src.utils.process_utils import process_pids

LOGGER = logging.getLogger("ppt_merge.hanshow")
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"


def _package_slide_count(path: Path) -> int | None:
    """한쇼가 반환한 문서가 실제 원본인지 확인할 수 있는 경우에만 교차 검사한다."""
    try:
        with ZipFile(path) as archive:
            xml = ET.fromstring(archive.read("ppt/presentation.xml"))
        ids = xml.find(P + "sldIdLst")
        return len(ids) if ids is not None else None
    except (OSError, BadZipFile, KeyError, ET.ParseError, ValueError):
        return None


class HanShowManager:
    """독립 한쇼 세션. 모든 COM 작업은 세션을 시작한 스레드에서 실행한다."""

    def __init__(self) -> None:
        self._app: Any = None
        self._com: Any = None
        self._documents: dict[Path, Any] = {}
        self._windows: dict[Path, Any] = {}
        self._pid: int | None = None
        self._thread_id: int | None = None

    def __enter__(self) -> HanShowManager:
        if self._thread_id is not None:
            raise PowerPointError("이미 사용 중인 한쇼 작업입니다.")
        try:
            before = process_pids("HShow.exe")
            if before:
                raise PowerPointBusyError("열어 둔 자료를 저장하고 한쇼를 닫은 뒤 다시 시도하세요.")
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            self._com = pythoncom
            self._thread_id = threading.get_ident()
            self._app = win32com.client.DispatchEx("HShow.Application")
            created = process_pids("HShow.exe") - before
            if len(created) != 1:
                raise PowerPointError("앱 소유 한쇼 프로세스를 식별하지 못했습니다.")
            self._pid = created.pop()
            LOGGER.info("한쇼 시작 pid=%s", self._pid)
            return self
        except BaseException as error:
            if self._com is not None:
                self._close()
            if isinstance(error, PowerPointError) or not isinstance(error, Exception):
                raise
            LOGGER.exception("한쇼 시작 실패")
            raise PowerPointError("한쇼를 시작하지 못했습니다. 설치 상태와 로그를 확인하세요.") from error

    def _assert_thread(self) -> None:
        if self._thread_id != threading.get_ident():
            raise PowerPointError("한쇼 작업은 세션을 시작한 스레드에서 실행해야 합니다.")

    def _open(self, path: Path, *, read_only: bool = True, with_window: bool = False) -> Any:
        self._assert_thread()
        path = path.resolve()
        if path not in self._documents:
            if path.suffix.lower() != ".show" or not path.is_file():
                raise PresentationOpenError("존재하는 SHOW 파일을 선택하세요.")
            try:
                if self._app.IsExistReadPassword(str(path)):
                    raise PresentationOpenError("암호 보호 SHOW 파일은 자동으로 열 수 없습니다.")
                expected_count = _package_slide_count(path)
                for attempt in range(3):
                    visible = with_window or expected_count in (None, 1) or attempt > 0
                    document = self._app.Presentations.Open(str(path), -1 if read_only else 0, 0,
                                                            -1 if visible else 0)
                    if document is None:
                        time.sleep(.4)
                        continue
                    count = int(document.Slides.Count)
                    full_name = str(document.FullName or '')
                    named = Path(full_name).is_absolute()
                    # 한 장짜리 기본 빈 문서도 Count=1이므로 실제 문서 경로를 확인한다.
                    # 일부 한쇼 테마는 이름 없는 새 문서로 열리지만 여러 장이면 구분할 수 있다.
                    matches_document = (named and Path(full_name).resolve() == path) or (not named and count > 1)
                    if (expected_count is None or count == expected_count) and matches_document:
                        self._documents[path] = document
                        if visible:
                            self._windows[path] = self._app.ActiveWindow
                        LOGGER.info("한쇼 열기 %s 읽기전용=%s 슬라이드=%s", path, read_only, count)
                        break
                    LOGGER.warning("한쇼 열기 결과 원본 불일치 %s 예상=%s 실제=%s 열기경로=%s 재시도=%s",
                                   path, expected_count, count, full_name, attempt + 1)
                    if document not in self._documents.values():
                        document.Close()
                    document = None
                    time.sleep(.4)
                else:
                    raise PresentationOpenError(f"한쇼에서 원본 슬라이드를 정확히 읽지 못했습니다: {path.name}")
            except PowerPointError:
                raise
            except Exception as error:
                LOGGER.exception("SHOW 파일 열기 실패 %s", path)
                raise PresentationOpenError("SHOW 파일을 열지 못했습니다. 한쇼에서 열기와 로그를 확인하세요.") from error
        return self._documents[path]

    def read_presentation(self, path: Path, cancel: CancelCallback | None = None) -> PresentationInfo:
        doc = slide = shape = None
        try:
            doc = self._open(path)
            items = []
            for index in range(1, int(doc.Slides.Count) + 1):
                check_cancel(cancel)
                slide = doc.Slides.Item(index)
                title = None
                try:
                    if slide.Shapes.HasTitle:
                        title = str(slide.Shapes.Title.TextFrame.TextRange.Text).strip() or None
                    else:
                        for shape_index in range(1, int(slide.Shapes.Count) + 1):
                            shape = slide.Shapes.Item(shape_index)
                            if shape.HasTextFrame and shape.TextFrame.HasText:
                                text = str(shape.TextFrame.TextRange.Text).strip()
                                if text:
                                    title = text.splitlines()[0]
                                    break
                except Exception:
                    LOGGER.debug("한쇼 슬라이드 제목 읽기 실패 %s #%s", path, index, exc_info=True)
                # 한쇼 COM에는 SlideID가 없다. 원본 해시와 함께 검증하는 1-based 번호를 사용한다.
                items.append(SlideItem(str(path), path.name, index, index, title=title))
                slide = shape = None
            return PresentationInfo(str(path), path.name, float(doc.PageSetup.SlideWidth),
                                    float(doc.PageSetup.SlideHeight), tuple(items))
        except PowerPointError:
            raise
        except Exception as error:
            LOGGER.exception("SHOW 정보 읽기 실패 %s", path)
            raise PresentationOpenError("SHOW 슬라이드 정보를 읽지 못했습니다.") from error
        finally:
            doc = slide = shape = None

    def read_slide_size(self, path: Path, index: int, slide_id: int) -> tuple[float, float]:
        doc = self._open(path)
        if index != slide_id or not 1 <= index <= int(doc.Slides.Count):
            raise SourceChangedError("SHOW 슬라이드가 변경되었습니다. 다시 읽어 주세요.")
        return float(doc.PageSetup.SlideWidth), float(doc.PageSetup.SlideHeight)

    def export_slide(self, path: Path, index: int, target: Path, width: int, height: int,
                     *, background: SlideBackground | None = None) -> None:
        if background is not None:
            raise ThumbnailError("SHOW 배경 미리보기는 수정된 임시 SHOW 파일에서 렌더링해야 합니다.")
        try:
            doc = self._open(path)
            window = self._windows.get(path.resolve())
            if window is not None:
                window.Activate()
            doc.Slides.Item(index).Export(str(target.resolve()), "PNG", width, height)
        except PowerPointError:
            raise
        except Exception as error:
            LOGGER.exception("한쇼 미리보기 실패 %s #%s", path, index)
            raise ThumbnailError("한쇼 슬라이드 미리보기를 만들지 못했습니다.") from error

    def compose(self, slides: tuple[SlideItem, ...], target: Path, width: float, height: float,
                progress: Callable[[str, int, str], None], cancel: CancelCallback | None = None) -> None:
        self._assert_thread()
        import win32clipboard

        target = target.resolve()
        seed = target.with_name("seed.show")
        first = slides[0]
        destination = source = source_window = destination_window = None
        saved = False
        try:
            # 원본과 동일한 페이지 설정·마스터를 보존하는 새 작업 복사본을 만든다.
            # 한쇼 PageSetup 변경 호출은 크기 조정 대화상자를 띄울 수 있다.
            check_cancel(cancel)
            shutil.copyfile(first.source_file, seed)
            destination = self._open(seed, read_only=False, with_window=True)
            destination_window = self._windows[seed]
            if first.slide_id != first.slide_index or not 1 <= first.slide_index <= int(destination.Slides.Count):
                raise SourceChangedError("첫 SHOW 슬라이드가 변경되었습니다.")
            actual_size = (round(float(destination.PageSetup.SlideWidth), 3),
                           round(float(destination.PageSetup.SlideHeight), 3))
            if actual_size != (round(width, 3), round(height, 3)):
                raise SourceChangedError("첫 SHOW의 슬라이드 크기가 변경되었습니다.")
            for index in range(int(destination.Slides.Count), 0, -1):
                check_cancel(cancel)
                if index != first.slide_index:
                    destination.Slides.Item(index).Delete()
            progress("copying", 1, first.source_file)
            for number, item in enumerate(slides[1:], 2):
                check_cancel(cancel)
                path = Path(item.source_file).resolve()
                source = self._open(path, with_window=True)
                source_window = self._windows[path]
                if item.slide_id != item.slide_index or not 1 <= item.slide_index <= int(source.Slides.Count):
                    raise SourceChangedError("SHOW 슬라이드 번호가 변경되었습니다.")
                source_window.Activate()
                source_window.ViewType = self._app.ppViewSlideSorter
                source_window.View.GotoSlide(item.slide_index)
                source.Slides.Item(item.slide_index).Select()
                if int(source_window.Selection.Type) != int(self._app.ppSelectionSlides):
                    raise GenerationError("한쇼 슬라이드를 선택하지 못했습니다.")
                sequence = win32clipboard.GetClipboardSequenceNumber()
                source_window.Selection.Copy()
                # 한쇼의 지연 클립보드 렌더링을 기다린 다음 정확히 한 장을 붙인다.
                deadline = time.monotonic() + 3
                while win32clipboard.GetClipboardSequenceNumber() == sequence and time.monotonic() < deadline:
                    check_cancel(cancel)
                    time.sleep(.05)
                sequence_after_copy = win32clipboard.GetClipboardSequenceNumber()
                if sequence_after_copy == sequence:
                    raise GenerationError("한쇼 슬라이드를 클립보드에 복사하지 못했습니다.")
                time.sleep(.3)
                destination_window.Activate()
                destination_window.ViewType = self._app.ppViewSlideSorter
                before = int(destination.Slides.Count)
                destination_window.View.GotoSlide(before)
                destination.Slides.Item(before).Select()
                if int(destination_window.Selection.Type) != int(self._app.ppSelectionSlides):
                    raise GenerationError("한쇼 붙여넣기 위치를 선택하지 못했습니다.")
                if win32clipboard.GetClipboardSequenceNumber() != sequence_after_copy:
                    raise GenerationError("한쇼 복사 중 클립보드가 변경되었습니다. 다시 시도하세요.")
                destination_window.View.Paste()
                deadline = time.monotonic() + 3
                while int(destination.Slides.Count) == before and time.monotonic() < deadline:
                    check_cancel(cancel)
                    time.sleep(.05)
                if int(destination.Slides.Count) != before + 1:
                    raise GenerationError("한쇼 슬라이드 붙여넣기 수가 올바르지 않습니다.")
                self._app.Run("PasteOptionOriginal")
                progress("copying", number, item.source_file)
            check_cancel(cancel)
            if int(destination.Slides.Count) != len(slides):
                raise GenerationError("결과 SHOW의 슬라이드 수가 올바르지 않습니다.")
            progress("saving", len(slides), "")
            destination_window.Activate()
            if not self._app.SaveAs(str(target)) or not target.is_file():
                raise GenerationError("한쇼가 SHOW 결과를 저장하지 못했습니다.")
            saved = True
        except PowerPointError:
            raise
        except Exception as error:
            LOGGER.exception("한쇼 슬라이드 병합 실패")
            raise GenerationError("한쇼 슬라이드를 병합하거나 저장하지 못했습니다. 로그를 확인하세요.") from error
        finally:
            if destination is not None and not saved:
                # 실패/취소 후 수정된 문서의 저장 확인 창을 막기 위해 임시 복사본만 저장한다.
                try:
                    destination_window.Activate()
                    self._app.SaveAs(str(target.with_name("discard.show")))
                except Exception:
                    LOGGER.exception("취소된 한쇼 작업 복사본 정리 실패")
            destination = source = source_window = destination_window = None

    def _close(self) -> None:
        self._assert_thread()
        self._windows.clear()
        errors = []
        doc = None
        for doc in reversed(list(self._documents.values())):
            try:
                doc.Close()
            except Exception as error:
                errors.append(error)
                LOGGER.exception("한쇼 문서 닫기 실패")
        doc = None
        self._documents.clear()
        if self._app is not None and self._pid is not None:
            try:
                self._app.Quit()
            except Exception as error:
                errors.append(error)
                LOGGER.exception("한쇼 종료 실패")
        self._app = None
        gc.collect()
        self._com.CoUninitialize()
        self._com = None
        self._thread_id = None
        deadline = time.monotonic() + 8
        while self._pid is not None and self._pid in process_pids("HShow.exe") and time.monotonic() < deadline:
            time.sleep(.1)
        if errors or (self._pid is not None and self._pid in process_pids("HShow.exe")):
            raise PowerPointError("한쇼 작업을 정상적으로 정리하지 못했습니다. 실행 로그를 확인하세요.")
        LOGGER.info("한쇼 종료 pid=%s", self._pid)
        self._pid = None

    def __exit__(self, exc_type, exc, traceback) -> None:
        self._close()
