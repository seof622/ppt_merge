"""SHOW 병합에 공통 파일 안전 저장 절차와 한쇼 네이티브 엔진을 연결한다."""

from pathlib import Path

from src.ppt.errors import CancelCallback, GenerationError, check_cancel
from src.ppt.formats import SHOW_SUFFIXES
from src.ppt.hanshow_manager import HanShowManager
from src.ppt.powerpoint_service import GenerationPlan, PowerPointService
from src.ppt.show_background import apply_show_backgrounds


class HanShowService(PowerPointService):
    source_suffixes = SHOW_SUFFIXES
    output_suffix = ".show"

    def __init__(self, backend_factory=HanShowManager, work_root: Path | None = None):
        super().__init__(backend_factory, work_root)

    def _source_metadata(self, source: Path, cancel: CancelCallback | None):
        with self._backend_factory() as backend:
            info = backend.read_presentation(source, cancel)
        return info.width_points, info.height_points, [slide.slide_id for slide in info.slides]

    def _finalize_result(self, plan: GenerationPlan, path: Path, cancel: CancelCallback | None) -> None:
        check_cancel(cancel)
        apply_show_backgrounds(path, {index: slide.background for index, slide in enumerate(plan.slides, 1)
                                      if slide.background is not None}, cancel)
        with self._backend_factory() as backend:
            info = backend.read_presentation(path, cancel)
        first = plan.sources[0]
        if (info.slide_count != len(plan.slides)
                or round(info.width_points, 3) != round(first.width_points, 3)
                or round(info.height_points, 3) != round(first.height_points, 3)):
            raise GenerationError("생성된 SHOW의 슬라이드 수 또는 크기가 올바르지 않습니다.")
