#!/usr/bin/env python3
"""Validate evidence-bound figure specs, build layered SVG, and render real previews."""

from __future__ import annotations

import argparse
import copy
import hashlib
import html
import importlib.util
import json
import math
import re
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


RELATIONS = {
    "activation": {"label": "Activation", "marker": "arrow", "dash": None, "directed": True},
    "inhibition": {"label": "Inhibition", "marker": "bar", "dash": None, "directed": True},
    "transition": {"label": "Transition", "marker": "arrow", "dash": None, "directed": True},
    "expression": {"label": "Expression", "marker": "arrow", "dash": None, "directed": True},
    "translocation": {"label": "Translocation", "marker": "arrow", "dash": "7 5", "directed": True},
    "modification": {"label": "Modification", "marker": "open-arrow", "dash": None, "directed": True},
    "association": {"label": "Association", "marker": None, "dash": None, "directed": False},
    "binding": {"label": "Binding", "marker": None, "dash": None, "directed": False},
    "unknown": {"label": "Uncertain relation", "marker": "open-arrow", "dash": "3 4", "directed": True},
}
SHAPES = {"rounded_rect", "rect", "ellipse", "diamond"}
ID_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_.:-]*$")
HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
PLACEHOLDERS = re.compile(r"\b(?:TODO|TBD|Lorem ipsum|PLACEHOLDER)\b", re.I)


def read_json(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError as exc:
        raise ValueError(f"missing file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in {path}: line {exc.lineno}, column {exc.colno}: {exc.msg}") from exc


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def evidence_ids(item: Any) -> list[str]:
    if not isinstance(item, dict):
        return []
    value = item.get("evidence", [])
    if isinstance(value, str):
        return [value]
    return [entry for entry in value if isinstance(entry, str)] if isinstance(value, list) else []


def validate_spec(spec: Any, input_root: Path | None = None) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(spec, dict):
        return ["figure spec must be a JSON object"], warnings
    evidence = spec.get("evidence", [])
    if not isinstance(evidence, list):
        return ["evidence must be a list"], warnings
    evidence_map: dict[str, dict[str, Any]] = {}
    for index, record in enumerate(evidence):
        if not isinstance(record, dict):
            errors.append(f"evidence[{index}] must be an object")
            continue
        identifier = record.get("id")
        if not isinstance(identifier, str) or not ID_PATTERN.match(identifier):
            errors.append(f"evidence[{index}] has an invalid id")
            continue
        if identifier in evidence_map:
            errors.append(f"duplicate evidence id: {identifier}")
        evidence_map[identifier] = record
        if not isinstance(record.get("source"), str) or not record["source"].strip():
            errors.append(f"evidence {identifier} lacks source")
        if not isinstance(record.get("locator"), str) or not record["locator"].strip():
            errors.append(f"evidence {identifier} lacks a page/cell/figure locator")
        if not any(isinstance(record.get(key), (str, int, float, list, dict)) and record.get(key) not in ("", [], {})
                   for key in ("quote", "observation", "data")):
            errors.append(f"evidence {identifier} needs quote, observation, or data")
        kind = record.get("kind", "explicit")
        if kind not in {"explicit", "inferred", "user_request"}:
            errors.append(f"evidence {identifier} has unsupported kind: {kind}")
        if kind == "inferred" and (not isinstance(record.get("uncertainty"), str) or not record["uncertainty"].strip()):
            errors.append(f"inferred evidence {identifier} must state uncertainty")
        if input_root and isinstance(record.get("source"), str):
            source = record["source"]
            if not re.match(r"^https?://", source):
                candidate = Path(source)
                if not candidate.is_absolute():
                    candidate = input_root / candidate
                try:
                    candidate.resolve().relative_to(input_root.resolve())
                except ValueError:
                    errors.append(f"evidence {identifier} source escapes input root: {source}")
                    continue
                if not candidate.is_file():
                    errors.append(f"evidence {identifier} source not found: {source}")
    collections = ("nodes", "edges", "groups", "annotations")
    all_ids: set[str] = set()
    for collection in collections:
        items = spec.get(collection, [])
        if not isinstance(items, list):
            errors.append(f"{collection} must be a list")
            continue
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                errors.append(f"{collection}[{index}] must be an object")
                continue
            identifier = item.get("id")
            if not isinstance(identifier, str) or not ID_PATTERN.match(identifier):
                errors.append(f"{collection}[{index}] has an invalid id")
                continue
            if identifier in all_ids:
                errors.append(f"duplicate figure element id: {identifier}")
            all_ids.add(identifier)
            label = item.get("label", item.get("text", ""))
            if isinstance(label, str) and PLACEHOLDERS.search(label):
                errors.append(f"{collection} {identifier} contains placeholder text")
            if item.get("role") not in {"panel_label", "decorative", "legend"} and not evidence_ids(item):
                errors.append(f"{collection} {identifier} has no evidence mapping")
            for evidence_id in evidence_ids(item):
                if evidence_id not in evidence_map:
                    errors.append(f"{collection} {identifier} references unknown evidence: {evidence_id}")
            for color_key in ("fill", "stroke", "color"):
                color = item.get(color_key)
                if color is not None and color != "none" and not HEX_COLOR.match(str(color)):
                    errors.append(f"{collection} {identifier} has invalid {color_key}: {color}")
    nodes = {item.get("id"): item for item in spec.get("nodes", []) if isinstance(item, dict)}
    for node in nodes.values():
        if node.get("shape", "rounded_rect") not in SHAPES:
            errors.append(f"node {node.get('id')} has unsupported shape: {node.get('shape')}")
        for key in ("x", "y", "w", "h"):
            if key in node and (not isinstance(node[key], (int, float)) or not math.isfinite(node[key])):
                errors.append(f"node {node.get('id')} has non-numeric {key}")
        if "w" in node and node["w"] <= 0 or "h" in node and node["h"] <= 0:
            errors.append(f"node {node.get('id')} has non-positive dimensions")
    for edge in spec.get("edges", []):
        if not isinstance(edge, dict):
            continue
        identifier = edge.get("id")
        relation = edge.get("relation")
        if relation not in RELATIONS:
            errors.append(f"edge {identifier} has unsupported relation: {relation}")
            continue
        if edge.get("source") not in nodes:
            errors.append(f"edge {identifier} has missing source node: {edge.get('source')}")
        if edge.get("target") not in nodes:
            errors.append(f"edge {identifier} has missing target node: {edge.get('target')}")
        if edge.get("source") == edge.get("target"):
            warnings.append(f"edge {identifier} is a self-loop; inspect routing manually")
        expected_direction = RELATIONS[relation]["directed"]
        if bool(edge.get("directed", expected_direction)) != expected_direction:
            errors.append(f"edge {identifier} direction conflicts with relation {relation}")
        if relation == "unknown":
            if not edge.get("uncertainty"):
                errors.append(f"uncertain edge {identifier} must state uncertainty")
            if any(evidence_map[e].get("kind") == "explicit" for e in evidence_ids(edge) if e in evidence_map):
                warnings.append(f"edge {identifier} is visually uncertain but cites explicit evidence; verify consistency")
    for group in spec.get("groups", []):
        if not isinstance(group, dict):
            continue
        contained = group.get("contains", [])
        if not isinstance(contained, list) or not contained:
            errors.append(f"group {group.get('id')} must list contained nodes")
            continue
        for node_id in contained:
            if node_id not in nodes:
                errors.append(f"group {group.get('id')} contains unknown node: {node_id}")
    width, height = spec.get("width", 1200), spec.get("height", 800)
    if not isinstance(width, int) or not isinstance(height, int) or width < 200 or height < 200:
        errors.append("width and height must be integers of at least 200 px")
    for node in nodes.values():
        if all(key in node for key in ("x", "y", "w", "h")):
            if node["x"] < 0 or node["y"] < 0 or node["x"] + node["w"] > width or node["y"] + node["h"] > height:
                errors.append(f"node {node.get('id')} extends outside the canvas")
    chart = spec.get("chart")
    if chart is not None:
        validate_chart(chart, evidence_map, errors, warnings)
    if not nodes and chart is None:
        errors.append("spec must contain nodes or a chart")
    return errors, warnings


def validate_chart(chart: Any, evidence_map: dict[str, dict[str, Any]], errors: list[str], warnings: list[str]) -> None:
    if not isinstance(chart, dict):
        errors.append("chart must be an object")
        return
    kind = chart.get("type")
    if kind not in {"bar", "line", "scatter"}:
        errors.append(f"unsupported chart type: {kind}")
        return
    for evidence_id in evidence_ids(chart):
        if evidence_id not in evidence_map:
            errors.append(f"chart references unknown evidence: {evidence_id}")
    if not evidence_ids(chart):
        errors.append("chart axes/title need evidence mapping")
    series = chart.get("series")
    if not isinstance(series, list) or not series:
        errors.append("chart.series must be a non-empty list")
        return
    names: set[str] = set()
    colors: dict[str, str] = {}
    for s_index, item in enumerate(series):
        if not isinstance(item, dict):
            errors.append(f"chart.series[{s_index}] must be an object")
            continue
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            errors.append(f"chart.series[{s_index}] lacks a name")
            continue
        if name in names:
            errors.append(f"duplicate chart series name: {name}")
        names.add(name)
        color = item.get("color")
        if not isinstance(color, str) or not HEX_COLOR.match(color):
            errors.append(f"series {name} needs a six-digit hex color")
        elif color.lower() in colors:
            errors.append(f"series {name} and {colors[color.lower()]} share a color; mapping is ambiguous")
        else:
            colors[color.lower()] = name
        if not evidence_ids(item):
            errors.append(f"series {name} has no evidence mapping")
        for evidence_id in evidence_ids(item):
            if evidence_id not in evidence_map:
                errors.append(f"series {name} references unknown evidence: {evidence_id}")
        points = item.get("points")
        if not isinstance(points, list) or not points:
            errors.append(f"series {name} has no source data points")
            continue
        for p_index, point in enumerate(points):
            if not isinstance(point, dict) or "x" not in point or "y" not in point:
                errors.append(f"series {name} point {p_index} needs x and y")
                continue
            try:
                hash(point["x"])
            except TypeError:
                errors.append(f"series {name} point {p_index} has an unhashable x category")
            if not isinstance(point["y"], (int, float)) or isinstance(point["y"], bool) or not math.isfinite(point["y"]):
                errors.append(f"series {name} point {p_index} has non-numeric y")
            if kind in {"line", "scatter"} and (not isinstance(point["x"], (int, float)) or isinstance(point["x"], bool)
                                               or not math.isfinite(point["x"])):
                errors.append(f"series {name} point {p_index} needs numeric x for {kind}")
            if not evidence_ids(point):
                errors.append(f"series {name} point {p_index} lacks cell-level evidence")
            for evidence_id in evidence_ids(point):
                if evidence_id not in evidence_map:
                    errors.append(f"series {name} point {p_index} references unknown evidence: {evidence_id}")
    if kind == "bar" and chart.get("y_min", 0) != 0:
        warnings.append("bar chart does not use a zero baseline; confirm that truncation is intentional and disclosed")
    for key in ("x_min", "x_max", "y_min", "y_max"):
        if key in chart and (not isinstance(chart[key], (int, float)) or not math.isfinite(chart[key])):
            errors.append(f"chart {key} must be finite numeric")
    if chart.get("y_min") is not None and chart.get("y_max") is not None and chart["y_min"] >= chart["y_max"]:
        errors.append("chart y_min must be smaller than y_max")


def normalized_spec(original: Any) -> Any:
    spec = copy.deepcopy(original)
    if not isinstance(spec, dict):
        return spec
    spec.setdefault("width", 1200)
    spec.setdefault("height", 800)
    spec.setdefault("font_family", "Arial, Helvetica, sans-serif")
    spec.setdefault("background", "#FFFFFF")
    for collection in ("nodes", "edges", "groups", "annotations", "evidence"):
        spec.setdefault(collection, [])
    nodes = spec["nodes"]
    if not isinstance(nodes, list):
        return spec
    missing = [node for node in nodes if isinstance(node, dict) and not all(key in node for key in ("x", "y"))]
    if missing:
        ranks = topological_ranks(spec)
        columns: dict[int, list[dict[str, Any]]] = {}
        for node in nodes:
            if not isinstance(node, dict):
                continue
            node.setdefault("w", 190)
            node.setdefault("h", 84)
            rank = ranks.get(node.get("id"), 0)
            columns.setdefault(rank, []).append(node)
        max_rank = max(columns, default=0)
        top = 120 if spec.get("title") else 70
        bottom = 100 if spec.get("legend") else 60
        usable_height = max(100, spec["height"] - top - bottom)
        for rank, column in columns.items():
            x = 70 + rank * ((spec["width"] - 140 - 190) / max(1, max_rank))
            total_height = sum(node.get("h", 84) for node in column) + 36 * (len(column) - 1)
            y = top + max(0, (usable_height - total_height) / 2)
            for node in column:
                if "x" not in node or "y" not in node:
                    node["x"], node["y"] = round(x, 2), round(y, 2)
                node.setdefault("w", 190)
                node.setdefault("h", 84)
                y += node["h"] + 36
    for node in nodes:
        if isinstance(node, dict):
            node.setdefault("w", 190)
            node.setdefault("h", 84)
            node.setdefault("shape", "rounded_rect")
            node.setdefault("fill", "#EAF2F8")
            node.setdefault("stroke", "#2C3E50")
    for group in spec["groups"]:
        if not isinstance(group, dict) or all(key in group for key in ("x", "y", "w", "h")):
            continue
        members = [node for node in nodes if isinstance(node, dict) and node.get("id") in group.get("contains", [])]
        if members:
            padding = group.get("padding", 28)
            x1 = min(node["x"] for node in members) - padding
            y1 = min(node["y"] for node in members) - padding - 18
            x2 = max(node["x"] + node["w"] for node in members) + padding
            y2 = max(node["y"] + node["h"] for node in members) + padding
            group.update({"x": round(x1, 2), "y": round(y1, 2), "w": round(x2 - x1, 2), "h": round(y2 - y1, 2)})
    return spec


def topological_ranks(spec: dict[str, Any]) -> dict[str, int]:
    node_ids = [node.get("id") for node in spec.get("nodes", []) if isinstance(node, dict)]
    outgoing = {node_id: [] for node_id in node_ids}
    indegree = {node_id: 0 for node_id in node_ids}
    for edge in spec.get("edges", []):
        if not isinstance(edge, dict) or edge.get("relation") in {"binding", "association"}:
            continue
        source, target = edge.get("source"), edge.get("target")
        if source in outgoing and target in outgoing and source != target:
            outgoing[source].append(target)
            indegree[target] += 1
    queue = sorted(node_id for node_id, degree in indegree.items() if degree == 0)
    ranks = {node_id: 0 for node_id in node_ids}
    visited = 0
    while queue:
        source = queue.pop(0)
        visited += 1
        for target in outgoing[source]:
            ranks[target] = max(ranks[target], ranks[source] + 1)
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)
    if visited != len(node_ids):
        # Feedback is scientifically valid; preserve it and keep cyclic nodes in one column.
        for node_id in node_ids:
            if indegree[node_id] > 0:
                ranks[node_id] = 0
    return ranks


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def attrs(values: dict[str, Any]) -> str:
    return " ".join(f'{key}="{esc(value)}"' for key, value in values.items() if value is not None)


def wrapped_lines(text: Any, width: float, font_size: int) -> list[str]:
    value = str(text or "")
    if not value:
        return []
    # Conservative mixed Latin/CJK wrapping; explicit newlines always take precedence.
    max_chars = max(4, int(width / (font_size * 0.62)))
    lines: list[str] = []
    for paragraph in value.split("\n"):
        current = ""
        tokens = re.findall(r"[A-Za-z0-9_+\-/%.]+\s*|\s+|.", paragraph)
        for token in tokens:
            if len(current) + len(token) > max_chars and current:
                lines.append(current.strip())
                current = token.lstrip()
            else:
                current += token
        if current or not paragraph:
            lines.append(current.strip())
    return lines


def svg_text(identifier: str, text: Any, x: float, y: float, width: float, font_size: int = 20,
             fill: str = "#17202A", anchor: str = "middle", weight: str = "normal",
             extra: dict[str, Any] | None = None) -> str:
    lines = wrapped_lines(text, width, font_size)
    line_height = round(font_size * 1.25, 2)
    start_y = y - (len(lines) - 1) * line_height / 2
    attributes = {"id": identifier, "x": round(x, 2), "y": round(start_y, 2), "fill": fill,
                  "font-size": font_size, "font-weight": weight, "text-anchor": anchor,
                  "dominant-baseline": "middle"}
    if extra:
        attributes.update(extra)
    parts = [f"<text {attrs(attributes)}>"]
    for index, line in enumerate(lines):
        dy = 0 if index == 0 else line_height
        parts.append(f'<tspan x="{round(x, 2)}" dy="{dy}">{esc(line)}</tspan>')
    parts.append("</text>")
    return "".join(parts)


def marker_defs() -> str:
    return """<defs>
<marker id="marker-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#34495E"/></marker>
<marker id="marker-open-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M 1 1 L 9 5 L 1 9" fill="none" stroke="#34495E" stroke-width="1.5"/></marker>
<marker id="marker-bar" viewBox="0 0 10 14" refX="1" refY="7" markerWidth="8" markerHeight="10" orient="auto"><path d="M 1 0 L 1 14" stroke="#34495E" stroke-width="2"/></marker>
</defs>"""


def node_svg(node: dict[str, Any]) -> str:
    identifier = node["id"]
    x, y, w, h = (float(node[key]) for key in ("x", "y", "w", "h"))
    shape = node.get("shape", "rounded_rect")
    common = {"id": f"{identifier}-shape", "fill": node.get("fill", "#EAF2F8"), "stroke": node.get("stroke", "#2C3E50"),
              "stroke-width": node.get("stroke_width", 2)}
    if shape == "ellipse":
        geometry = f'<ellipse {attrs({"cx": w/2, "cy": h/2, "rx": w/2, "ry": h/2, **common})}/>'
    elif shape == "diamond":
        geometry = f'<polygon {attrs({"points": f"{w/2},0 {w},{h/2} {w/2},{h} 0,{h/2}", **common})}/>'
    else:
        radius = 14 if shape == "rounded_rect" else 0
        geometry = f'<rect {attrs({"x": 0, "y": 0, "width": w, "height": h, "rx": radius, **common})}/>'
    font_size = int(node.get("font_size", 20))
    text = svg_text(f"{identifier}-label", node.get("label", ""), w/2, h/2, w-20, font_size,
                    fill=node.get("text_color", "#17202A"), weight=node.get("font_weight", "normal"))
    return f'<g {attrs({"id": identifier, "class": "node", "transform": f"translate({x} {y})", "data-evidence": " ".join(evidence_ids(node))})}>{geometry}{text}</g>'


def boundary_point(node: dict[str, Any], toward_x: float, toward_y: float) -> tuple[float, float]:
    cx, cy = node["x"] + node["w"] / 2, node["y"] + node["h"] / 2
    dx, dy = toward_x - cx, toward_y - cy
    if dx == 0 and dy == 0:
        return cx, cy
    scale_x = (node["w"] / 2) / abs(dx) if dx else float("inf")
    scale_y = (node["h"] / 2) / abs(dy) if dy else float("inf")
    scale = min(scale_x, scale_y)
    return cx + dx * scale, cy + dy * scale


def edge_svg(edge: dict[str, Any], nodes: dict[str, dict[str, Any]]) -> str:
    source, target = nodes[edge["source"]], nodes[edge["target"]]
    scx, scy = source["x"] + source["w"]/2, source["y"] + source["h"]/2
    tcx, tcy = target["x"] + target["w"]/2, target["y"] + target["h"]/2
    x1, y1 = boundary_point(source, tcx, tcy)
    x2, y2 = boundary_point(target, scx, scy)
    bend = float(edge.get("bend", 0))
    if bend:
        mx, my = (x1+x2)/2, (y1+y2)/2
        dx, dy = x2-x1, y2-y1
        length = max(1.0, math.hypot(dx, dy))
        cx, cy = mx - dy/length*bend, my + dx/length*bend
        path = f"M {x1:.2f} {y1:.2f} Q {cx:.2f} {cy:.2f} {x2:.2f} {y2:.2f}"
        label_x, label_y = (x1+2*cx+x2)/4, (y1+2*cy+y2)/4
    else:
        path = f"M {x1:.2f} {y1:.2f} L {x2:.2f} {y2:.2f}"
        label_x, label_y = (x1+x2)/2, (y1+y2)/2
    relation = RELATIONS[edge["relation"]]
    marker = f"url(#marker-{relation['marker']})" if relation["marker"] else None
    path_attributes = {"id": edge["id"], "class": "edge " + edge["relation"], "d": path,
        "fill": "none", "stroke": edge.get("color", "#34495E"), "stroke-width": edge.get("stroke_width", 2.2),
        "stroke-dasharray": relation["dash"], "marker-end": marker, "data-source": edge["source"],
        "data-target": edge["target"], "data-relation": edge["relation"], "data-evidence": " ".join(evidence_ids(edge))}
    path_element = "<path " + attrs(path_attributes) + "/>"
    label = ""
    if edge.get("label"):
        lines = wrapped_lines(edge["label"], 180, int(edge.get("font_size", 16)))
        label_width = min(180, max(30, max(len(line) for line in lines) * 9 + 12))
        label_height = max(24, len(lines)*20+8)
        label = f'<rect {attrs({"x": label_x-label_width/2, "y": label_y-label_height/2, "width": label_width,
            "height": label_height, "rx": 4, "fill": "#FFFFFF", "fill-opacity": 0.92})}/>'
        label += svg_text(f"{edge['id']}-label", edge["label"], label_x, label_y, 180,
                          int(edge.get("font_size", 16)), fill=edge.get("text_color", "#2C3E50"))
    return f'<g class="edge-group">{path_element}{label}</g>'


def nice_step(span: float, target_ticks: int = 5) -> float:
    if span <= 0:
        return 1.0
    raw = span / target_ticks
    power = 10 ** math.floor(math.log10(raw))
    fraction = raw / power
    nice = 1 if fraction <= 1 else 2 if fraction <= 2 else 5 if fraction <= 5 else 10
    return nice * power


def tick_values(minimum: float, maximum: float) -> list[float]:
    step = nice_step(maximum-minimum)
    start = math.ceil(minimum/step)*step
    values = []
    value = start
    while value <= maximum + step*1e-8 and len(values) < 100:
        values.append(round(value, 12))
        value += step
    return values


def number_label(value: float) -> str:
    if abs(value) >= 10000 or (abs(value) < 0.001 and value != 0):
        return f"{value:.2e}"
    return f"{value:.6g}"


def chart_svg(chart: dict[str, Any], width: int, height: int) -> str:
    left, right, top, bottom = 105, 45, 115, 105
    plot_w, plot_h = width-left-right, height-top-bottom
    series = chart["series"]
    kind = chart["type"]
    all_y = [point["y"] for item in series for point in item["points"]]
    y_min = chart.get("y_min", min(all_y))
    y_max = chart.get("y_max", max(all_y))
    if kind == "bar" and "y_min" not in chart:
        y_min = min(0, y_min)
    if kind == "bar" and "y_max" not in chart:
        y_max = max(0, y_max)
    if y_min == y_max:
        y_min -= 0.5 if y_min == 0 else abs(y_min)*0.1
        y_max += 0.5 if y_max == 0 else abs(y_max)*0.1
    margin = (y_max-y_min)*0.06
    if "y_min" not in chart:
        y_min -= margin
    if "y_max" not in chart:
        y_max += margin
    def sy(value: float) -> float:
        return top + (y_max-value)/(y_max-y_min)*plot_h
    categories: list[Any] = []
    all_x: list[float] = []
    if kind == "bar":
        for item in series:
            for point in item["points"]:
                if point["x"] not in categories:
                    categories.append(point["x"])
    else:
        all_x = [point["x"] for item in series for point in item["points"]]
    x_min = chart.get("x_min", min(all_x) if all_x else 0)
    x_max = chart.get("x_max", max(all_x) if all_x else 1)
    if x_min == x_max:
        x_min, x_max = x_min-0.5, x_max+0.5
    def sx_numeric(value: float) -> float:
        return left + (value-x_min)/(x_max-x_min)*plot_w
    parts = ['<g id="chart" class="chart">']
    for tick in tick_values(y_min, y_max):
        y = sy(tick)
        parts.append(f'<line {attrs({"x1": left, "x2": width-right, "y1": y, "y2": y, "class": "grid", "stroke": "#D5DBDB", "stroke-width": 1})}/>')
        parts.append(svg_text(f"y-tick-{number_label(tick)}", number_label(tick), left-12, y, 70, 15, anchor="end"))
    parts.append(f'<line {attrs({"x1": left, "x2": left, "y1": top, "y2": height-bottom, "stroke": "#17202A", "stroke-width": 1.8})}/>')
    parts.append(f'<line {attrs({"x1": left, "x2": width-right, "y1": height-bottom, "y2": height-bottom, "stroke": "#17202A", "stroke-width": 1.8})}/>')
    if kind == "bar":
        group_width = plot_w/max(1, len(categories))
        bar_width = group_width*0.68/max(1, len(series))
        for s_index, item in enumerate(series):
            point_map = {point["x"]: point for point in item["points"]}
            for c_index, category in enumerate(categories):
                if category not in point_map:
                    continue
                point = point_map[category]
                x = left+c_index*group_width+group_width*0.16+s_index*bar_width
                baseline = min(max(0, y_min), y_max)
                y0, y1 = sy(baseline), sy(point["y"])
                rect_y, rect_h = min(y0, y1), max(1, abs(y0-y1))
                parts.append(f'<rect {attrs({"id": f"bar-{s_index}-{c_index}", "class": "data-bar", "x": x, "y": rect_y,
                    "width": bar_width*0.9, "height": rect_h, "fill": item["color"], "data-series": item["name"],
                    "data-x": category, "data-y": point["y"], "data-evidence": " ".join(evidence_ids(point))})}/>')
                if chart.get("show_values"):
                    parts.append(svg_text(f"bar-value-{s_index}-{c_index}", number_label(point["y"]), x+bar_width*0.45,
                                          rect_y-12 if point["y"] >= 0 else rect_y+rect_h+12, group_width, 14))
        for c_index, category in enumerate(categories):
            x = left+(c_index+0.5)*group_width
            parts.append(svg_text(f"x-category-{c_index}", category, x, height-bottom+25, group_width-8, 16))
    else:
        for s_index, item in enumerate(series):
            coordinates = [(sx_numeric(point["x"]), sy(point["y"])) for point in item["points"]]
            if kind == "line":
                parts.append(f'<polyline {attrs({"id": f"series-line-{s_index}", "points": " ".join(f"{x:.2f},{y:.2f}" for x,y in coordinates),
                    "fill": "none", "stroke": item["color"], "stroke-width": 2.5, "data-series": item["name"],
                    "data-evidence": " ".join(evidence_ids(item))})}/>')
            for p_index, (point, (x, y)) in enumerate(zip(item["points"], coordinates)):
                parts.append(f'<circle {attrs({"id": f"point-{s_index}-{p_index}", "class": "data-point", "cx": x, "cy": y,
                    "r": item.get("marker_size", 5), "fill": item["color"], "data-series": item["name"], "data-x": point["x"],
                    "data-y": point["y"], "data-evidence": " ".join(evidence_ids(point))})}/>')
        for tick in tick_values(x_min, x_max):
            x = sx_numeric(tick)
            parts.append(svg_text(f"x-tick-{number_label(tick)}", number_label(tick), x, height-bottom+25, 80, 15))
    def axis_text(label: Any, unit: Any) -> str:
        base = str(label or "")
        return f"{base} ({unit})" if unit and str(unit) not in base else base
    parts.append(svg_text("x-axis-label", axis_text(chart.get("x_label"), chart.get("x_unit")),
                          left+plot_w/2, height-30, plot_w, 19, weight="bold",
                          extra={"data-evidence": " ".join(evidence_ids(chart))}))
    y_label = svg_text("y-axis-label", axis_text(chart.get("y_label"), chart.get("y_unit")), 0, 0, plot_h, 19, weight="bold",
                       extra={"data-evidence": " ".join(evidence_ids(chart))})
    parts.append(f'<g transform="translate(30 {top+plot_h/2}) rotate(-90)">{y_label}</g>')
    legend_x = left
    legend_y = 80
    for index, item in enumerate(series):
        x = legend_x + index*180
        parts.append(f'<rect {attrs({"x": x, "y": legend_y-8, "width": 18, "height": 12, "fill": item["color"]})}/>')
        parts.append(svg_text(f"series-legend-{index}", item["name"], x+26, legend_y, 145, 16, anchor="start",
                              extra={"data-evidence": " ".join(evidence_ids(item))}))
    parts.append("</g>")
    return "".join(parts)


def build_svg(spec: dict[str, Any]) -> str:
    width, height = spec["width"], spec["height"]
    title = spec.get("title", "")
    description = spec.get("description", "Evidence-bound editable scientific figure")
    metadata = html.escape(json.dumps({"schema_version": spec.get("schema_version", "1.0"),
                                       "case_id": spec.get("case_id"), "evidence": spec["evidence"]},
                                      ensure_ascii=False), quote=False)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" font-family="{esc(spec.get("font_family", "Arial, Helvetica, sans-serif"))}" role="img" aria-labelledby="figure-title figure-desc">',
             f'<title id="figure-title">{esc(title or "Scientific figure")}</title>',
             f'<desc id="figure-desc">{esc(description)}</desc>',
             f'<metadata id="figure-provenance">{metadata}</metadata>', marker_defs(),
             f'<rect id="canvas-background" x="0" y="0" width="{width}" height="{height}" fill="{spec.get("background", "#FFFFFF")}"/>']
    if title:
        parts.append(svg_text("figure-heading", title, width/2, 38, width-80, int(spec.get("title_font_size", 28)), weight="bold"))
    if spec.get("chart"):
        parts.append(chart_svg(spec["chart"], width, height))
    nodes = {node["id"]: node for node in spec["nodes"]}
    parts.append('<g id="layer-groups" data-layer="groups">')
    for group in spec["groups"]:
        if not all(key in group for key in ("x", "y", "w", "h")):
            continue
        parts.append(f'<g {attrs({"id": group["id"], "class": "group", "data-evidence": " ".join(evidence_ids(group))})}>')
        background_id = str(group["id"]) + "-background"
        parts.append(f'<rect {attrs({"id": background_id, "x": group["x"], "y": group["y"], "width": group["w"], "height": group["h"],
            "rx": 12, "fill": group.get("fill", "#F8F9F9"), "fill-opacity": group.get("fill_opacity", 0.65),
            "stroke": group.get("stroke", "#85929E"), "stroke-width": group.get("stroke_width", 1.6),
            "stroke-dasharray": group.get("dash", "5 4")})}/>')
        if group.get("label"):
            parts.append(svg_text(f"{group['id']}-label", group["label"], group["x"]+14, group["y"]+18,
                                  group["w"]-28, int(group.get("font_size", 17)), anchor="start", weight="bold"))
        parts.append("</g>")
    parts.append("</g>")
    parts.append('<g id="layer-edges" data-layer="relationships">')
    for edge in spec["edges"]:
        parts.append(edge_svg(edge, nodes))
    parts.append("</g>")
    parts.append('<g id="layer-nodes" data-layer="entities">')
    for node in spec["nodes"]:
        parts.append(node_svg(node))
    parts.append("</g>")
    parts.append('<g id="layer-annotations" data-layer="annotations">')
    for annotation in spec["annotations"]:
        parts.append(svg_text(annotation["id"], annotation.get("text", ""), annotation.get("x", 30), annotation.get("y", 30),
                              annotation.get("w", 300), int(annotation.get("font_size", 18)),
                              fill=annotation.get("color", "#17202A"), anchor=annotation.get("anchor", "start"),
                              weight=annotation.get("font_weight", "normal"),
                              extra={"class": "annotation", "data-evidence": " ".join(evidence_ids(annotation))}))
    parts.append("</g>")
    if spec.get("legend"):
        parts.append('<g id="layer-legend" data-layer="legend">')
        x, y = spec.get("legend_x", 60), spec.get("legend_y", height-45)
        for index, item in enumerate(spec["legend"]):
            relation_name = item.get("relation")
            if relation_name not in RELATIONS:
                continue
            relation = RELATIONS[relation_name]
            item_x = x + index*190
            marker = f"url(#marker-{relation['marker']})" if relation["marker"] else None
            parts.append(f'<line {attrs({"x1": item_x, "x2": item_x+52, "y1": y, "y2": y, "stroke": item.get("color", "#34495E"),
                "stroke-width": 2.2, "stroke-dasharray": relation["dash"], "marker-end": marker})}/>')
            parts.append(svg_text(f"legend-{index}", item.get("label", relation["label"]), item_x+64, y, 120, 16, anchor="start"))
        parts.append("</g>")
    parts.append("</svg>")
    return "".join(parts) + "\n"


def report_validation(spec: Any, input_root: Path | None, report_path: Path | None) -> int:
    normalized = normalized_spec(spec)
    errors, warnings = validate_spec(normalized, input_root)
    report = {"status": "pass" if not errors else "fail", "errors": errors, "warnings": warnings}
    if report_path:
        write_json(report_path, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if errors else 0


def command_validate(args: argparse.Namespace) -> int:
    spec = read_json(args.spec)
    if args.normalized:
        write_json(args.normalized, normalized_spec(spec))
    return report_validation(spec, args.input_root, args.report)


def command_build(args: argparse.Namespace) -> int:
    spec = normalized_spec(read_json(args.spec))
    errors, warnings = validate_spec(spec, args.input_root)
    report = {"status": "pass" if not errors else "fail", "errors": errors, "warnings": warnings}
    if args.report:
        write_json(args.report, report)
    if errors:
        print(json.dumps(report, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(build_svg(spec), encoding="utf-8")
    ET.parse(args.output)
    if args.normalized:
        write_json(args.normalized, spec)
    print(json.dumps({**report, "svg": str(args.output), "bytes": args.output.stat().st_size,
                      "sha256": sha256(args.output)}, ensure_ascii=False, indent=2))
    return 0


def svg_dimensions(path: Path) -> tuple[int, int]:
    root = ET.parse(path).getroot()
    match = re.search(r"viewBox\s*=\s*['\"]\s*[\d.-]+[\s,]+[\d.-]+[\s,]+([\d.]+)[\s,]+([\d.]+)", path.read_text(encoding="utf-8"))
    if match:
        return math.ceil(float(match.group(1))), math.ceil(float(match.group(2)))
    return math.ceil(float(root.attrib.get("width", "1200").replace("px", ""))), math.ceil(float(root.attrib.get("height", "800").replace("px", "")))


def available_backend(requested: str) -> str:
    if requested != "auto":
        return requested
    if importlib.util.find_spec("cairosvg"):
        return "cairosvg"
    for name in ("rsvg-convert", "inkscape", "convert"):
        if shutil.which(name):
            return {"convert": "imagemagick"}.get(name, name)
    return "unavailable"


def render_one(source: Path, target: Path, fmt: str, backend: str, dpi: int, pixel_width: int | None) -> dict[str, Any]:
    target.parent.mkdir(parents=True, exist_ok=True)
    # Never let a stale preview from an earlier render masquerade as this run's output.
    if target.exists():
        target.unlink()
    width, _ = svg_dimensions(source)
    output_width = pixel_width or round(width*dpi/96)
    record: dict[str, Any] = {"format": fmt, "backend": backend, "dpi": dpi, "output": str(target), "status": "failed"}
    try:
        if backend == "cairosvg":
            import cairosvg  # type: ignore
            if fmt == "png":
                cairosvg.svg2png(url=str(source), write_to=str(target), output_width=output_width, dpi=dpi)
            else:
                cairosvg.svg2pdf(url=str(source), write_to=str(target), dpi=dpi)
            command = None
        else:
            executable = {"rsvg-convert": "rsvg-convert", "inkscape": "inkscape", "imagemagick": "convert"}.get(backend)
            if not executable or not shutil.which(executable):
                raise RuntimeError(f"render backend is unavailable: {backend}")
            if backend == "rsvg-convert":
                command = [executable, "--format", fmt, "--dpi-x", str(dpi), "--dpi-y", str(dpi), "--output", str(target), str(source)]
            elif backend == "inkscape":
                command = [executable, str(source), f"--export-type={fmt}", f"--export-filename={target}", f"--export-dpi={dpi}"]
                if fmt == "png":
                    command.append(f"--export-width={output_width}")
            else:
                command = [executable, "-density", str(dpi), str(source), "-background", "white", "-flatten", str(target)]
            completed = subprocess.run(command, capture_output=True, text=True, timeout=120, check=False)
            record["command"] = command
            record["returncode"] = completed.returncode
            record["stderr"] = completed.stderr[-2000:]
            if completed.returncode != 0:
                raise RuntimeError(f"renderer exited {completed.returncode}")
        if not target.is_file() or target.stat().st_size < 20:
            raise RuntimeError("renderer did not create a non-empty output")
        if fmt == "png":
            with target.open("rb") as handle:
                header = handle.read(24)
            if len(header) != 24 or header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
                raise RuntimeError("output is not a valid PNG with an IHDR header")
            record["pixel_width"], record["pixel_height"] = struct.unpack(">II", header[16:24])
        else:
            if not target.read_bytes().startswith(b"%PDF-"):
                raise RuntimeError("output is not a PDF")
        record.update({"status": "rendered", "bytes": target.stat().st_size, "sha256": sha256(target)})
    except Exception as exc:
        record["error"] = str(exc)
    return record


def command_export(args: argparse.Namespace) -> int:
    if not args.svg.is_file():
        raise ValueError(f"missing SVG: {args.svg}")
    backend = available_backend(args.backend)
    formats = [item.strip().lower() for item in args.formats.split(",") if item.strip()]
    if not formats or any(fmt not in {"png", "pdf"} for fmt in formats):
        raise ValueError("--formats must be png, pdf, or png,pdf")
    records = []
    for fmt in formats:
        target = args.output_dir / f"{args.svg.stem}.{fmt}"
        records.append(render_one(args.svg, target, fmt, backend, args.dpi, args.pixel_width))
    report = {"status": "rendered" if all(record["status"] == "rendered" for record in records) else "partial" if any(record["status"] == "rendered" for record in records) else "failed",
              "source_svg": str(args.svg), "source_sha256": sha256(args.svg), "renders": records}
    if args.report:
        write_json(args.report, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "rendered" else 1


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    validate = commands.add_parser("validate", help="validate evidence, relation semantics, and chart mappings")
    validate.add_argument("--spec", type=Path, required=True)
    validate.add_argument("--input-root", type=Path)
    validate.add_argument("--report", type=Path)
    validate.add_argument("--normalized", type=Path)
    validate.set_defaults(function=command_validate)
    build = commands.add_parser("build", help="build a layered editable SVG from a validated spec")
    build.add_argument("--spec", type=Path, required=True)
    build.add_argument("--output", type=Path, required=True)
    build.add_argument("--input-root", type=Path)
    build.add_argument("--report", type=Path)
    build.add_argument("--normalized", type=Path)
    build.set_defaults(function=command_build)
    export = commands.add_parser("export", help="render real PNG/PDF previews using an available backend")
    export.add_argument("--svg", type=Path, required=True)
    export.add_argument("--output-dir", type=Path, required=True)
    export.add_argument("--formats", default="png,pdf")
    export.add_argument("--dpi", type=int, default=300)
    export.add_argument("--pixel-width", type=int)
    export.add_argument("--backend", choices=("auto", "cairosvg", "rsvg-convert", "inkscape", "imagemagick"), default="auto")
    export.add_argument("--report", type=Path)
    export.set_defaults(function=command_export)
    return root


def main() -> int:
    args = parser().parse_args()
    if getattr(args, "dpi", 300) < 72:
        print(json.dumps({"status": "error", "error": "dpi must be at least 72"}), file=sys.stderr)
        return 2
    try:
        return args.function(args)
    except (ValueError, OSError, ET.ParseError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
