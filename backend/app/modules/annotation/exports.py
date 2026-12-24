"""Read-only export of saved answers from the latest indexed recognition."""
from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.phase2 import Bill, BillAnnotation, BillArtifactFile, Dataset, RecognitionItem, SourceFile
from app.modules.annotation import service
from app.modules.data_source import service as sources
from app.modules.data_source.customer_guard import customer_access_allowed

Error = service.AnnotationServiceError
_LOGICAL_SUFFIX = re.compile(r"(?:^|_)(D\d+(?:_P\d+)?|\(\d+\))$", re.IGNORECASE)


def _bill_labels(bills: list[Bill]) -> dict[str, str]:
    """Use no suffix for a single bill; reserve unique human-readable labels otherwise."""
    if len(bills) == 1:
        return {bills[0].id: ""}
    labels = {}
    used = set()
    for bill in bills:
        match = _LOGICAL_SUFFIX.search(bill.stem)
        if match and match.group(1).upper() not in used:
            label = match.group(1).upper()
            labels[bill.id] = "_" + label
            used.add(label)
    index = 1
    for bill in bills:
        if bill.id in labels:
            continue
        while f"D{index}" in used:
            index += 1
        label = f"D{index}"
        labels[bill.id] = "_" + label
        used.add(label)
    return labels


class AttachmentUnavailable(ValueError):
    pass


def _relative(path: str) -> PurePosixPath:
    value = PurePosixPath(service._normalize_relative(path))
    for part in value.parts:
        _component(part)
    return value


def _component(name: str) -> str:
    if (not name or name in {".", ".."} or name[-1] in ". "
            or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
            or re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])", name.split(".")[0])):
        raise Error("导出文件名称不安全", 409)
    return name


def _selection(db: Session, *, bill_id: str | None, dataset_id: str | None,
               folder_path: str = ""):
    if bool(bill_id) == bool(dataset_id) or (bill_id and folder_path):
        raise Error("请选择一个账票或一个文件夹")
    single = None
    if bill_id:
        bill, item, source, _ = service._get_bill_context(db, bill_id)
        single = (bill, item, source)
        dataset_id = source.dataset_id
        folder_path = str(_relative(source.relative_path).parent)
        if folder_path == ".":
            folder_path = ""
    ds = db.get(Dataset, dataset_id)
    if ds is None:
        raise Error("测试集不存在", 404)
    folder = _relative(folder_path).as_posix() if folder_path else ""
    query = (select(SourceFile, RecognitionItem, Bill, BillAnnotation)
             .join(RecognitionItem, RecognitionItem.source_file_id == SourceFile.id)
             .outerjoin(Bill, Bill.item_id == RecognitionItem.id)
             .outerjoin(BillAnnotation, BillAnnotation.bill_id == Bill.id)
             .where(*service._bill_conditions(dataset_id=ds.id, folder_path=folder))
             .order_by(RecognitionItem.recognition_date.desc(), SourceFile.relative_path,
                       RecognitionItem.id, Bill.stem))
    # Start from recognition items (including ones without a bill yet). Selecting
    # annotated bills first would incorrectly fall back to a prior recognition.
    latest: dict[str, list] = {}
    for row in db.execute(query):
        source, item, bill, answer = row
        key = _relative(source.relative_path).as_posix().casefold()
        if single and key != _relative(single[2].relative_path).as_posix().casefold():
            continue
        group = latest.setdefault(key, [])
        if not group or group[0][1].id == item.id:
            group.append(row)
        elif group[0][1].recognition_date == item.recognition_date:
            raise Error("同一路径的最新识别记录存在冲突，请先确认数据", 409)
    if single:
        group = next(iter(latest.values()), [])
        if not group or group[0][1].id != single[1].id:
            raise Error("当前账票不是最新识别结果，请切换到最新识别日期", 409)
        latest = {key: [r for r in rows if r[2] is not None and r[2].id == bill_id]
                  for key, rows in latest.items()}
    return ds, latest, single[0].stem if single else (PurePosixPath(folder).name if folder else _root_name(ds))


def _root_name(ds: Dataset) -> str:
    return _component(PureWindowsPath(ds.source_root).name or ds.name)


def _eligible(bill: Bill | None, answer: BillAnnotation | None) -> bool:
    return bool(bill is not None and answer is not None
                and bill.annotation_state == "ANNOTATED" and bill.classification_state == "CLASSIFIED")


def preview(db: Session, **scope) -> dict:
    _, groups, name = _selection(db, **scope)
    eligible = sum(_eligible(b, a) for rows in groups.values() for _, _, b, a in rows)
    total = sum(b is not None for rows in groups.values() for _, _, b, _ in rows)
    return {"name": name, "eligible": eligible, "total": total, "skipped": total - eligible}


def _cell_text(value: Any) -> str | None:
    if value is None:
        return None
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, allow_nan=False)
    if len(text) > 32767 or ILLEGAL_CHARACTERS_RE.search(text):
        raise Error("字段内容超出 Excel 单元格支持范围", 409)
    return text


def _append(sheet, values) -> None:
    sheet.append([_cell_text(value) for value in values])
    for cell in sheet[sheet.max_row]:
        if cell.value is not None:
            # Preserve leading zeros/long IDs/dates and prevent formula execution.
            cell.data_type = "s"


def _sheet_name(workbook: Workbook, name: str) -> str:
    base = re.sub(r'[\\/*?:\[\]]', "_", name).strip("'")[:31] or "表格"
    candidate = base
    index = 2
    while candidate.casefold() in {s.casefold() for s in workbook.sheetnames}:
        suffix = "_" + str(index)
        candidate = base[:31-len(suffix)] + suffix
        index += 1
    return candidate


def _workbook(answer: dict, source: dict) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "テキスト項目"
    _append(sheet, ["項目名", "正解データ"])
    fields, _ = service._field_index(answer)
    for field in fields:
        _append(sheet, [field["name"], field["value"]])
    originals = {t["table_key"]: t for t in service._table_specs(source)}
    for table in service._table_specs(answer):
        sheet = workbook.create_sheet(_sheet_name(workbook, table["tableName"]))
        columns = table["columns"] or originals.get(table["table_key"], {}).get("columns", [])
        if columns:
            _append(sheet, columns)
        for row in table["rows"]:
            _append(sheet, [row.get(column) for column in columns])
    out = io.BytesIO()
    workbook.save(out)
    return out.getvalue()


def _verified_answer(db: Session, bill: Bill, annotation: BillAnnotation):
    result = db.scalar(select(BillArtifactFile).where(
        BillArtifactFile.bill_id == bill.id, BillArtifactFile.kind == service.JSON_KIND))
    if result is None or result.sha256 != annotation.source_sha256:
        raise Error("标准答案关联的原识别结果不可用", 409)
    source, _ = service._load_artifact_json(result)
    path = service._workspace_file(annotation.answer_relative_path)
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != annotation.answer_sha256:
        raise Error("标准答案文件校验失败", 409)
    answer = json.loads(payload.decode("utf-8-sig"))
    if not isinstance(answer, dict):
        raise Error("标准答案 JSON 无效", 409)
    service._field_index(answer)
    service._table_specs(answer)
    return payload, answer, source


def _original_path(ds: Dataset, source: SourceFile) -> tuple[Path, bool]:
    customer = ds.source_kind == "CUSTOMER_X"
    guard = customer_access_allowed if customer else lambda: None
    guard()
    root = sources.dataset_directory(ds)
    guard()
    resolved_root = root.resolve(strict=True)
    path = root
    for part in _relative(source.relative_path).parts:
        guard()
        path = path / part
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise Error("原图路径包含链接", 403)
    guard()
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(resolved_root):
        raise Error("原图路径越界", 403)
    guard()
    if not path.is_file():
        raise Error("原图不可用", 404)
    return service._io_path(path.absolute()), customer


def _copy_verified(z: ZipFile, name: str, path: Path, digest: str, size: int,
                   temp_dir: Path, *, customer: bool = False) -> None:
    # Buffer on local disk, not in memory or directly into the ZIP: if the
    # file changes or cutoff is reached midway, do not publish partial bytes.
    guard = customer_access_allowed if customer else lambda: None
    sha = hashlib.sha256()
    length = 0
    with tempfile.TemporaryFile(dir=temp_dir) as saved:
        try:
            guard()
            with path.open("rb") as stream:
                while True:
                    guard()
                    chunk = stream.read(1024 * 1024)
                    if not chunk:
                        break
                    sha.update(chunk)
                    length += len(chunk)
                    saved.write(chunk)
        except (ValueError, OSError) as exc:
            # The entry has not been created yet.
            raise AttachmentUnavailable("附件读取失败") from exc
        if sha.hexdigest() != digest or length != size:
            raise AttachmentUnavailable("附件文件校验失败")
        saved.seek(0)
        with z.open(name, "w", force_zip64=True) as entry:
            shutil.copyfileobj(saved, entry)


def _available_name(path: PurePosixPath, used: set[str]) -> str:
    name = path.as_posix()
    index = 2
    while name.casefold() in used:
        name = path.with_name(f"{path.stem}_{index}{path.suffix}").as_posix()
        index += 1
    used.add(name.casefold())
    return name


def _source_folders(ds: Dataset, groups: dict[str, list]) -> dict[str, PurePosixPath]:
    root = PurePosixPath(_root_name(ds))
    occupied = {str(root).casefold()}
    files = {key: _relative(rows[0][0].relative_path) for key, rows in groups.items() if rows}
    # Reserve original directory names so a same-named source stem cannot
    # merge into an actual child directory; resolve case-insensitive collisions.
    for path in files.values():
        occupied.update(str(root / parent).casefold() for parent in path.parents)
    result = {}
    for key, path in sorted(files.items()):
        candidate = root / path.parent / _component(path.stem)
        if candidate.as_posix().casefold() in occupied:
            candidate = candidate.with_name(_component(path.name))
        # A directory ending in a file suffix is intentional for collisions.
        result[key] = PurePosixPath(_available_name(candidate, occupied))
    return result


def _manifest(rows: list[list[Any]]) -> bytes:
    wb = Workbook()
    sheet = wb.active
    sheet.title = "导出明细"
    _append(sheet, ["原文件相对路径", "账票", "识别日期", "结果", "说明"])
    for row in rows:
        _append(sheet, row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def create_export(db: Session, *, json_format: bool, excel: bool, images: bool,
                  original: bool, **scope) -> tuple[Path, str, int, int, bool]:
    if not json_format and not excel:
        raise Error("JSON 和 Excel 至少选择一种")
    ds, groups, name = _selection(db, **scope)
    folders = _source_folders(ds, groups)
    if not any(_eligible(b, a) for rows in groups.values() for _, _, b, a in rows):
        raise Error("最新识别记录中没有已保存标准答案的账票", 409)
    temp_dir, _ = service._ensure_answer_parent("recovery/annotation_exports/placeholder.zip")
    with tempfile.NamedTemporaryFile(dir=temp_dir, suffix=".zip", delete=False) as tmp:
        path = Path(tmp.name)
    exported = skipped = 0
    records: list[list[Any]] = []
    issues = False
    used: set[str] = set()
    try:
        with ZipFile(path, "w", compression=ZIP_DEFLATED, allowZip64=True) as z:
            for key, rows in groups.items():
                if not rows:
                    continue
                folder = folders[key]
                exported_source = False
                source, item, _, _ = rows[0]
                labels = _bill_labels(list(db.scalars(select(Bill).where(
                    Bill.item_id == item.id).order_by(Bill.stem, Bill.id))))
                for source, item, bill, annotation in rows:
                    prefix = [source.relative_path.replace("\\", "/"), bill.stem if bill else "", item.recognition_date]
                    if not _eligible(bill, annotation):
                        skipped += int(bill is not None)
                        records.append(prefix + ["跳过", "未保存标准答案" if bill else "最新识别尚无账票"])
                        issues = True
                        continue
                    try:
                        payload, answer, source_data = _verified_answer(db, bill, annotation)
                        bill_label = labels[bill.id]
                        xlsx = _workbook(answer, source_data) if excel else None
                    except (ValueError, OSError, UnicodeError):
                        records.append(prefix + ["跳过", "标准答案或字段格式不可用"])
                        skipped += 1
                        issues = True
                        continue
                    if json_format:
                        z.writestr(_available_name(folder / f"OCR抽出データ{bill_label}.json", used), payload)
                    if xlsx is not None:
                        z.writestr(_available_name(folder / f"OCR抽出データ{bill_label}.xlsx", used), xlsx)
                    exported += 1
                    exported_source = True
                    notes = []
                    if images:
                        artifacts = list(db.scalars(select(BillArtifactFile).where(
                            BillArtifactFile.bill_id == bill.id, BillArtifactFile.kind == service.IMAGE_KIND
                        ).order_by(BillArtifactFile.relative_path)))
                        if not artifacts:
                            notes.append("未找到导出图")
                        for page_index, artifact in enumerate(artifacts, 1):
                            try:
                                asset = service._workspace_file(artifact.relative_path)
                                asset_name = _component(asset.name)
                                page_label = f"_P{page_index}" if len(artifacts) > 1 else ""
                                entry = _available_name(
                                    folder / f"AI前処理後のファイル{bill_label}{page_label}{Path(asset_name).suffix}", used
                                )
                            except (ValueError, OSError):
                                notes.append("部分导出图不可用或校验失败")
                                continue
                            try:
                                _copy_verified(z, entry, asset, artifact.sha256, artifact.size, temp_dir)
                            except AttachmentUnavailable:
                                notes.append("部分导出图不可用或校验失败")
                    issues = issues or bool(notes)
                    records.append(prefix + ["部分成功" if notes else "成功", "；".join(notes)])
                if original and exported_source:
                    try:
                        if item.source_hash != source.sha256:
                            raise Error("原图与识别记录不一致", 409)
                        asset, customer = _original_path(ds, source)
                        entry = _available_name(folder / f"元ファイル{_relative(source.relative_path).suffix}", used)
                    except (ValueError, OSError):
                        asset = None
                    try:
                        if asset is None:
                            raise AttachmentUnavailable("原图不可用")
                        _copy_verified(z, entry, asset, source.sha256, source.size, temp_dir, customer=customer)
                    except AttachmentUnavailable:
                        issues = True
                        records.append([source.relative_path, "", item.recognition_date, "部分成功",
                                        "原图不可用、校验失败或客户源盘访问受限"])
            if not exported:
                raise Error("没有可导出的有效标准答案", 409)
            if issues:
                z.writestr("导出明细.xlsx", _manifest(records))
        filename = f"{_component(name)}_标准答案_{datetime.now():%Y%m%d_%H%M%S}.zip"
        return path, filename, exported, skipped, issues
    except BaseException:
        path.unlink(missing_ok=True)
        raise
