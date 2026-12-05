#!/usr/bin/env python3
"""Apply auditable, targeted SVG edits while preserving unrelated source elements."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from xml.dom import minidom


def read_json(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError as exc:
        raise ValueError(f"missing file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in {path}: line {exc.lineno}, column {exc.colno}: {exc.msg}") from exc


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def id_map(document: minidom.Document) -> dict[str, minidom.Element]:
    result: dict[str, minidom.Element] = {}
    for element in document.getElementsByTagName("*"):
        identifier = element.getAttribute("id")
        if identifier:
            if identifier in result:
                raise ValueError(f"duplicate SVG id: {identifier}")
            result[identifier] = element
    return result


def text_content(element: minidom.Element) -> str:
    return "".join(node.data for node in element.childNodes if node.nodeType in {node.TEXT_NODE, node.CDATA_SECTION_NODE})


def all_text_nodes(element: minidom.Element) -> list[minidom.Text]:
    nodes: list[minidom.Text] = []
    for child in element.childNodes:
        if child.nodeType in {child.TEXT_NODE, child.CDATA_SECTION_NODE}:
            nodes.append(child)
        elif child.nodeType == child.ELEMENT_NODE:
            nodes.extend(all_text_nodes(child))
    return nodes


def descendant_ids(element: minidom.Element) -> set[str]:
    result = {element.getAttribute("id")} if element.getAttribute("id") else set()
    for child in element.childNodes:
        if child.nodeType == child.ELEMENT_NODE:
            result.update(descendant_ids(child))
    return result


def apply_operation(document: minidom.Document, operation: Any) -> tuple[dict[str, Any], set[str]]:
    if not isinstance(operation, dict):
        raise ValueError("each edit operation must be an object")
    identifier = operation.get("id")
    if not isinstance(identifier, str) or not identifier:
        raise ValueError("edit operation lacks target id")
    targets = id_map(document)
    if identifier not in targets:
        raise ValueError(f"target id not found: {identifier}")
    target = targets[identifier]
    kind = operation.get("op")
    record: dict[str, Any] = {"id": identifier, "op": kind, "reason": operation.get("reason"),
                              "evidence": operation.get("evidence", [])}
    if kind == "set_text":
        value = operation.get("value")
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"set_text for {identifier} needs a non-empty string value")
        nodes = all_text_nodes(target)
        record["old"] = "".join(node.data for node in nodes)
        if nodes:
            nodes[0].data = value
            for node in nodes[1:]:
                node.data = ""
        else:
            target.appendChild(document.createTextNode(value))
        record["new"] = value
    elif kind in {"set_attribute", "remove_attribute"}:
        attribute = operation.get("attribute")
        if not isinstance(attribute, str) or not attribute or attribute == "id":
            raise ValueError(f"{kind} for {identifier} needs a non-id attribute")
        record["attribute"] = attribute
        record["old"] = target.getAttribute(attribute) if target.hasAttribute(attribute) else None
        if kind == "remove_attribute":
            target.removeAttribute(attribute)
            record["new"] = None
        else:
            value = operation.get("value")
            if not isinstance(value, (str, int, float)):
                raise ValueError(f"set_attribute for {identifier} needs a scalar value")
            target.setAttribute(attribute, str(value))
            record["new"] = str(value)
    elif kind == "set_style_property":
        property_name = operation.get("property")
        value = operation.get("value")
        if not isinstance(property_name, str) or not property_name or not isinstance(value, (str, int, float)):
            raise ValueError(f"set_style_property for {identifier} needs property and scalar value")
        declarations = []
        for item in target.getAttribute("style").split(";"):
            if ":" in item:
                key, current = item.split(":", 1)
                declarations.append((key.strip(), current.strip()))
        styles = dict(declarations)
        record["property"] = property_name
        record["old"] = styles.get(property_name)
        styles[property_name] = str(value)
        target.setAttribute("style", "; ".join(f"{key}: {current}" for key, current in styles.items()))
        record["new"] = str(value)
    else:
        raise ValueError(f"unsupported edit operation: {kind}")
    if not record["reason"]:
        raise ValueError(f"edit {identifier} needs a scientific/source-preserving reason")
    if not record["evidence"]:
        raise ValueError(f"edit {identifier} needs at least one evidence id")
    # Parent XML serialization includes the requested descendant change. Treat only
    # the target subtree and its ancestors as affected; all sibling branches must
    # remain byte-equivalent at the element level.
    affected = descendant_ids(target)
    parent = target.parentNode
    while parent and parent.nodeType == parent.ELEMENT_NODE:
        if parent.getAttribute("id"):
            affected.add(parent.getAttribute("id"))
        parent = parent.parentNode
    return record, affected


def command_edit(args: argparse.Namespace) -> int:
    source = args.source.resolve()
    output = args.output.resolve()
    if source == output:
        raise ValueError("source and output must differ; never overwrite the original")
    if not source.is_file():
        raise ValueError(f"missing source SVG: {source}")
    specification = read_json(args.edits)
    operations = specification.get("operations") if isinstance(specification, dict) else specification
    if not isinstance(operations, list) or not operations:
        raise ValueError("edit specification must contain a non-empty operations list")
    try:
        document = minidom.parse(str(source))
    except (ET.ParseError, minidom.ExpatError) as exc:
        raise ValueError(f"invalid SVG XML: {exc}") from exc
    before = {identifier: element.toxml() for identifier, element in id_map(document).items()}
    affected: set[str] = set()
    records = []
    for operation in operations:
        record, ids = apply_operation(document, operation)
        records.append(record)
        affected.update(ids)
    after_map = id_map(document)
    if set(before) != set(after_map):
        raise ValueError("edit changed the SVG id inventory; targeted edits must preserve ids")
    unintended = [identifier for identifier in before if identifier not in affected and before[identifier] != after_map[identifier].toxml()]
    if unintended:
        raise ValueError(f"unrequested elements changed: {unintended}")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(document.toxml(encoding="utf-8"))
    ET.parse(output)
    log = {
        "status": "edited",
        "source_svg": str(source),
        "source_sha256": digest(source),
        "output_svg": str(output),
        "output_sha256": digest(output),
        "case_id": specification.get("case_id") if isinstance(specification, dict) else None,
        "changes": records,
        "preservation": {
            "source_id_count": len(before),
            "allowed_changed_ids": sorted(affected),
            "unchanged_unrequested_ids": len(before)-len(affected),
            "unrequested_changes": unintended,
            "note": "Original source remains unchanged; XML formatting may be normalized while unrelated element content is preserved.",
        },
    }
    if args.log:
        write_json(args.log, log)
    print(json.dumps(log, ensure_ascii=False, indent=2))
    return 0


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument("--source", type=Path, required=True)
    root.add_argument("--edits", type=Path, required=True, help="JSON with operations and optional case_id")
    root.add_argument("--output", type=Path, required=True)
    root.add_argument("--log", type=Path, required=True)
    return root


def main() -> int:
    args = parser().parse_args()
    try:
        return command_edit(args)
    except (ValueError, OSError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
