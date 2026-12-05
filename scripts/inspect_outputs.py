#!/usr/bin/env python3
"""Inspect editability, evidence references, and actual rendered SVG/PNG/PDF outputs."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


def read_json(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError as exc:
        raise ValueError(f"missing file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in {path}: {exc}") from exc


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def inspect_svg(path: Path, spec_path: Path | None, errors: list[str], warnings: list[str]) -> dict[str, Any]:
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        errors.append(f"SVG XML parse failed: {exc}")
        return {"path": str(path), "status": "failed"}
    identifiers: list[str] = []
    text_count = 0
    image_count = 0
    evidence_references: set[str] = set()
    for element in root.iter():
        if element.attrib.get("id"):
            identifiers.append(element.attrib["id"])
        name = local_name(element.tag)
        if name == "text":
            text_count += 1
        elif name == "image":
            image_count += 1
        elif name in {"script", "foreignObject"}:
            warnings.append(f"SVG contains {name}; review renderer compatibility")
        for reference in element.attrib.get("data-evidence", "").split():
            evidence_references.add(reference)
    duplicates = sorted({identifier for identifier in identifiers if identifiers.count(identifier) > 1})
    if duplicates:
        errors.append(f"duplicate SVG ids: {duplicates}")
    if text_count == 0:
        errors.append("SVG contains no editable text elements")
    if image_count:
        warnings.append(f"SVG contains {image_count} embedded/raster image elements; confirm they are required source imagery")
    width = root.attrib.get("width")
    height = root.attrib.get("height")
    if not width or not height or not root.attrib.get("viewBox"):
        errors.append("SVG needs explicit width, height, and viewBox")
    expected_ids: set[str] = set()
    declared_evidence: set[str] = set()
    if spec_path:
        spec = read_json(spec_path)
        for collection in ("nodes", "edges", "groups", "annotations"):
            for item in spec.get(collection, []):
                if isinstance(item, dict) and isinstance(item.get("id"), str):
                    expected_ids.add(item["id"])
        declared_evidence = {item["id"] for item in spec.get("evidence", []) if isinstance(item, dict) and isinstance(item.get("id"), str)}
        missing = sorted(expected_ids-set(identifiers))
        if missing:
            errors.append(f"SVG lacks spec element ids: {missing}")
        unknown = sorted(evidence_references-declared_evidence)
        if unknown:
            errors.append(f"SVG references undeclared evidence ids: {unknown}")
        missing_evidence = sorted(declared_evidence-evidence_references)
        if missing_evidence:
            warnings.append(f"evidence ids not referenced by SVG elements: {missing_evidence}")
    return {"path": str(path), "status": "inspected", "bytes": path.stat().st_size,
            "sha256": digest(path), "width": width, "height": height, "editable_text_elements": text_count,
            "raster_image_elements": image_count, "id_count": len(identifiers),
            "evidence_reference_count": len(evidence_references)}


def inspect_png(path: Path, svg: dict[str, Any], min_dpi: int, errors: list[str], warnings: list[str]) -> dict[str, Any]:
    with path.open("rb") as handle:
        header = handle.read(24)
    if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        errors.append("PNG signature/IHDR check failed")
        return {"path": str(path), "status": "failed"}
    width, height = struct.unpack(">II", header[16:24])
    if width < 2 or height < 2:
        errors.append("PNG has invalid dimensions")
    result: dict[str, Any] = {"path": str(path), "status": "inspected", "bytes": path.stat().st_size,
                              "sha256": digest(path), "pixel_width": width, "pixel_height": height}
    try:
        svg_width = float(str(svg.get("width", "")).replace("px", ""))
        effective_dpi = width*96/svg_width
        result["effective_horizontal_dpi"] = round(effective_dpi, 2)
        if effective_dpi+0.01 < min_dpi:
            errors.append(f"PNG effective resolution {effective_dpi:.1f} dpi is below requested {min_dpi} dpi")
    except (ValueError, ZeroDivisionError):
        warnings.append("could not calculate PNG effective resolution")
    if importlib.util.find_spec("PIL"):
        from PIL import Image, ImageStat
        with Image.open(path) as image:
            image.load()
            rgb = image.convert("RGB")
            extrema = rgb.getextrema()
            result["channel_extrema"] = extrema
            result["channel_stddev"] = [round(value, 4) for value in ImageStat.Stat(rgb).stddev]
            if all(low == high for low, high in extrema):
                errors.append("PNG is a uniform-color/blank rendering")
    else:
        warnings.append("Pillow unavailable; PNG pixel-content check was not run")
    return result


def inspect_pdf(path: Path, errors: list[str], warnings: list[str]) -> dict[str, Any]:
    data = path.read_bytes()
    if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-2048:]:
        errors.append("PDF header/EOF check failed")
    result: dict[str, Any] = {"path": str(path), "status": "inspected", "bytes": len(data), "sha256": digest(path)}
    if shutil.which("pdfinfo"):
        completed = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True, timeout=30, check=False)
        result["pdfinfo_returncode"] = completed.returncode
        if completed.returncode:
            errors.append("pdfinfo could not parse the rendered PDF")
        else:
            match = re.search(r"^Pages:\s+(\d+)", completed.stdout, re.M)
            if match:
                result["pages"] = int(match.group(1))
                if result["pages"] < 1:
                    errors.append("PDF has no pages")
    else:
        warnings.append("pdfinfo unavailable; PDF page count was not independently checked")
    if shutil.which("pdffonts"):
        completed = subprocess.run(["pdffonts", str(path)], capture_output=True, text=True, timeout=30, check=False)
        result["pdffonts_returncode"] = completed.returncode
        if completed.returncode == 0:
            rows = [line for line in completed.stdout.splitlines()[2:] if line.strip()]
            result["font_count"] = len(rows)
            result["font_rows"] = rows[:50]
            not_embedded = [row for row in rows if re.search(r"\sno\s+(?:yes|no)\s", row)]
            if not_embedded:
                warnings.append(f"possible non-embedded PDF fonts: {not_embedded}")
    else:
        result["font_embedding"] = "not_checked"
        warnings.append("pdffonts unavailable; font embedding was not certified")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--svg", type=Path, required=True)
    parser.add_argument("--png", type=Path)
    parser.add_argument("--pdf", type=Path)
    parser.add_argument("--spec", type=Path)
    parser.add_argument("--render-report", type=Path)
    parser.add_argument("--min-dpi", type=int, default=300)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    errors: list[str] = []
    warnings: list[str] = []
    try:
        if not args.svg.is_file() or args.svg.stat().st_size == 0:
            raise ValueError(f"missing or empty SVG: {args.svg}")
        svg = inspect_svg(args.svg, args.spec, errors, warnings)
        report: dict[str, Any] = {"svg": svg, "errors": errors, "warnings": warnings}
        if args.png:
            if not args.png.is_file():
                errors.append(f"missing PNG: {args.png}")
            else:
                report["png"] = inspect_png(args.png, svg, args.min_dpi, errors, warnings)
        if args.pdf:
            if not args.pdf.is_file():
                errors.append(f"missing PDF: {args.pdf}")
            else:
                report["pdf"] = inspect_pdf(args.pdf, errors, warnings)
        if not args.png and not args.pdf:
            errors.append("at least one real PNG/PDF preview must be supplied")
        if args.render_report:
            render = read_json(args.render_report)
            report["render_backend_report"] = render
            if render.get("status") != "rendered":
                errors.append("render report does not confirm complete PNG/PDF rendering")
            if render.get("source_sha256") != svg.get("sha256"):
                errors.append("rendered previews are stale: source SVG hash differs from render report")
        else:
            warnings.append("no renderer report supplied; backend provenance is unverified")
        report["status"] = "pass" if not errors else "fail"
        write_json(args.report, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if errors else 0
    except (ValueError, OSError) as exc:
        failure = {"status": "error", "error": str(exc), "errors": errors, "warnings": warnings}
        if args.report:
            write_json(args.report, failure)
        print(json.dumps(failure, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
