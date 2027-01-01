"""임시 SHOW 패키지의 슬라이드별 배경 채우기를 변경한다."""

from __future__ import annotations

from copy import copy
import hashlib
import os
from pathlib import Path
import posixpath
import tempfile
from xml.dom import minidom
from xml.parsers.expat import ExpatError
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile

from src.models.slide_model import SlideBackground
from src.ppt.background_preservation import (CT, P, R, REL, _child, _package_element,
                                              _rels_part, _slide_parts)
from src.ppt.errors import CancelCallback, GenerationError, PowerPointError, check_cancel

A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def apply_show_backgrounds(target: Path, backgrounds: dict[int, SlideBackground],
                           cancel: CancelCallback | None = None) -> None:
    """1부터 시작하는 출력 순서에 적용하고 완성된 임시 파일로 원자적으로 교체한다."""
    if not backgrounds:
        return
    if target.suffix.lower() != ".show":
        raise GenerationError("SHOW 배경 변경은 SHOW 파일에서만 수행할 수 있습니다.")
    updates: dict[str, bytes] = {}
    staged = None
    try:
        with ZipFile(target) as source:
            names = set(source.namelist())
            if len(names) != len(source.infolist()):
                raise GenerationError("SHOW 파일에 중복된 패키지 항목이 있습니다.")
            parts = _slide_parts(source)
            if len({part for _, part in parts}) != len(parts):
                raise GenerationError("SHOW 슬라이드의 파일 참조가 중복되어 있습니다.")
            types = minidom.parseString(source.read("[Content_Types].xml"))
            known_types = {node.getAttribute("PartName"): node.getAttribute("ContentType")
                           for node in types.getElementsByTagNameNS(CT, "Override")}
            images: dict[Path, str] = {}
            for index, background in backgrounds.items():
                check_cancel(cancel)
                if type(index) is not int or not 1 <= index <= len(parts):
                    raise GenerationError("배경을 변경할 SHOW 슬라이드 번호가 올바르지 않습니다.")
                part = parts[index - 1][1]
                document = minidom.parseString(source.read(part))
                common = _child(document.documentElement, P, "cSld")
                if common is None:
                    raise GenerationError("SHOW 슬라이드의 배경 정보를 읽지 못했습니다.")
                if background.color is not None:
                    fill = f'<a:solidFill><a:srgbClr val="{background.color[1:]}"/></a:solidFill>'
                else:
                    image = Path(background.image_path)
                    if image not in images:
                        data = image.read_bytes()
                        content_type = {'.png': 'image/png', '.jpg': 'image/jpeg'}.get(image.suffix)
                        digest = hashlib.sha256(data).hexdigest()
                        if not content_type or image.stem != digest:
                            raise GenerationError("작업에 저장한 배경 이미지가 변경되었습니다. 다시 선택해 주세요.")
                        media = f"ppt/media/background_{digest}{image.suffix}"
                        if media in names and source.read(media) != data:
                            raise GenerationError("SHOW 배경 이미지 저장 경로가 충돌했습니다.")
                        updates[media] = data
                        if '/' + media not in known_types:
                            override = _package_element(types, CT, "Override",
                                                        {"PartName": "/" + media, "ContentType": content_type})
                            types.documentElement.appendChild(override)
                            known_types['/' + media] = content_type
                        elif known_types['/' + media] != content_type:
                            raise GenerationError("SHOW 배경 이미지 형식이 올바르지 않습니다.")
                        images[image] = media
                    media = images[image]
                    rels_part = _rels_part(part)
                    rels = minidom.parseString(source.read(rels_part) if rels_part in names
                                              else f'<Relationships xmlns="{REL}"/>')
                    used = {node.getAttribute("Id") for node in rels.getElementsByTagNameNS(REL, "Relationship")}
                    number = 1
                    while f"rIdBackground{number}" in used:
                        number += 1
                    rid = f"rIdBackground{number}"
                    rels.documentElement.appendChild(_package_element(rels, REL, "Relationship", {
                        "Id": rid, "Type": R + "/image", "Target": posixpath.relpath(media, posixpath.dirname(part))}))
                    updates[rels_part] = rels.toxml(encoding="utf-8")
                    fill = (f'<a:blipFill><a:blip r:embed="{rid}"/><a:srcRect/>'
                            '<a:stretch><a:fillRect/></a:stretch></a:blipFill>')
                element = minidom.parseString(f'<p:bg xmlns:p="{P}" xmlns:a="{A}" xmlns:r="{R}">'
                                              f'<p:bgPr>{fill}<a:effectLst/></p:bgPr></p:bg>')
                new_background = document.importNode(element.documentElement, True)
                old_background = _child(common, P, "bg")
                if old_background is None:
                    common.insertBefore(new_background, common.firstChild)
                else:
                    common.replaceChild(new_background, old_background)
                updates[part] = document.toxml(encoding="utf-8")
            if any(background.image_path for background in backgrounds.values()):
                updates["[Content_Types].xml"] = types.toxml(encoding="utf-8")

            with tempfile.NamedTemporaryFile(prefix="show-background-", suffix=".show", dir=target.parent,
                                             delete=False) as temporary:
                staged = Path(temporary.name)
            with ZipFile(staged, "w") as output:
                output.comment = source.comment
                for info in source.infolist():
                    check_cancel(cancel)
                    if info.filename in updates:
                        output.writestr(copy(info), updates.pop(info.filename))
                    elif info.is_dir():
                        output.writestr(copy(info), b"")
                    else:
                        with source.open(info) as original, output.open(copy(info), "w") as destination:
                            while block := original.read(1024 * 1024):
                                check_cancel(cancel)
                                destination.write(block)
                for name, data in updates.items():
                    check_cancel(cancel)
                    output.writestr(name, data)
        check_cancel(cancel)
        os.replace(staged, target)
    except PowerPointError:
        raise
    except (BadZipFile, OSError, KeyError, ValueError, TypeError, AttributeError, ExpatError, ET.ParseError) as error:
        raise GenerationError("SHOW 배경 정보를 변경하지 못했습니다. 파일 형식이나 이미지 상태를 확인하세요.") from error
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)
