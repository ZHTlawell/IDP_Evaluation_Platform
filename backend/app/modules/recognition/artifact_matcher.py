"""Pure matching logic for processed images and JSON; classification must be explicit."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from collections.abc import Iterable

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"}
JSON_EXTS = {".json"}


@dataclass(frozen=True)
class MatchedBill:
    stem: str
    image: str
    json_file: str | None
    classification_state: str
    status: str
    annotation_state: str


class MatchError(ValueError):
    pass


def match_exported_bills(images: Iterable[str], json_files: Iterable[str],
                         classified: dict[str, str | None]) -> tuple[list[MatchedBill], list[str]]:
    def index(files: Iterable[str], extensions: set[str]) -> dict[str, str]:
        mapping: dict[str, str] = {}
        for raw in files:
            name = Path(raw).name
            ext = Path(name).suffix.lower()
            if ext not in extensions:
                raise MatchError("Unexpected artifact type")
            stem = Path(name).stem
            if not stem or stem.casefold() in mapping:
                raise MatchError("Duplicate or empty artifact stem: " + stem)
            mapping[stem.casefold()] = raw
        return mapping

    pictures = index(images, IMAGE_EXTS)
    results = index(json_files, JSON_EXTS)
    seen = {stem.casefold() for stem in classified}
    if not set(pictures).issubset(seen):
        raise MatchError("Explicit classification is required for every exported image")
    if set(results) - set(pictures):
        raise MatchError("JSON without corresponding processed image")
    matched: list[MatchedBill] = []
    errors: list[str] = []
    for key, image in sorted(pictures.items()):
        original_stem = Path(image).stem
        typ = next((v for k, v in classified.items() if k.casefold() == key), None)
        # None = confirmed unclassified, not "unknown"; all image keys are required above.
        json_file = results.get(key)
        if typ is None:
            if json_file:
                errors.append("UNCLASSIFIED_WITH_JSON:" + original_stem)
            matched.append(MatchedBill(original_stem, image, json_file, "UNCLASSIFIED", "NO_ANNOTATION",
                                       "NOT_REQUIRED"))
        elif json_file is None:
            errors.append("CLASSIFIED_JSON_MISSING:" + original_stem)
            matched.append(MatchedBill(original_stem, image, None, "CLASSIFIED", "EXCEPTION",
                                       "UNANNOTATED"))
        else:
            matched.append(MatchedBill(original_stem, image, json_file, "CLASSIFIED", "READY",
                                       "UNANNOTATED"))
    return matched, errors
