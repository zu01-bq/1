#!/usr/bin/env python3
"""Initialize and check a case-bound result.json without inventing contract fields."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import OrderedDict
from pathlib import Path
from typing import Any


def read_json(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle, object_pairs_hook=OrderedDict)
    except FileNotFoundError as exc:
        raise ValueError(f"missing file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in {path}: line {exc.lineno}, column {exc.colno}: {exc.msg}") from exc


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    temporary.replace(path)


def case_identifier(case: Any) -> Any:
    if not isinstance(case, dict):
        return None
    for key in ("case_id", "caseId", "id"):
        if key in case and isinstance(case[key], (str, int)):
            return case[key]
    for key in ("case", "input", "metadata"):
        nested = case.get(key)
        if isinstance(nested, dict):
            value = case_identifier(nested)
            if value is not None:
                return value
    return None


def output_contract(case: Any) -> Any:
    if not isinstance(case, dict):
        return None
    for key in ("output_contract", "outputContract"):
        if key in case:
            return case[key]
    for key in ("case", "input"):
        nested = case.get(key)
        if isinstance(nested, dict):
            for contract_key in ("output_contract", "outputContract"):
                if contract_key in nested:
                    return nested[contract_key]
    return None


def default_for(spec: Any) -> Any:
    if isinstance(spec, dict):
        if "default" in spec:
            return spec["default"]
        kind = spec.get("type")
        if kind == "array" or spec.get("items") is not None:
            return []
        if kind == "object" or spec.get("properties") is not None:
            return {}
        if "enum" in spec and isinstance(spec["enum"], list) and spec["enum"]:
            return None
        if isinstance(spec.get("value"), (str, int, float, bool, list, dict)):
            return None
    return None


def field_from_item(item: Any) -> tuple[str | None, Any]:
    if isinstance(item, str):
        return item, None
    if isinstance(item, dict):
        for key in ("name", "key", "id", "field", "path"):
            if isinstance(item.get(key), str) and item[key].strip():
                return item[key], default_for(item)
    return None, None


def contract_fields(contract: Any) -> OrderedDict[str, Any]:
    """Extract field names from common JSON-schema and list/dict contract forms."""
    fields: OrderedDict[str, Any] = OrderedDict()
    if contract is None:
        return fields
    if isinstance(contract, list):
        for item in contract:
            name, default = field_from_item(item)
            if name:
                fields[name] = default
        return fields
    if not isinstance(contract, dict):
        return fields
    for key in ("fields", "outputs", "required_fields"):
        if isinstance(contract.get(key), list):
            for item in contract[key]:
                name, default = field_from_item(item)
                if name:
                    fields[name] = default
            if fields:
                return fields
    if isinstance(contract.get("properties"), dict):
        for name, spec in contract["properties"].items():
            fields[name] = default_for(spec)
        return fields
    # A direct mapping of output name to a type/description is also common.
    reserved = {"type", "required", "additionalProperties", "description", "title", "$schema"}
    for name, spec in contract.items():
        if name not in reserved and isinstance(name, str):
            fields[name] = default_for(spec)
    return fields


def required_fields(contract: Any, fields: OrderedDict[str, Any]) -> set[str]:
    if isinstance(contract, dict) and isinstance(contract.get("required"), list):
        return {name for name in contract["required"] if isinstance(name, str)}
    if isinstance(contract, list) or (isinstance(contract, dict) and isinstance(contract.get("fields"), list)):
        items = contract if isinstance(contract, list) else contract["fields"]
        required: set[str] = set()
        for item in items:
            name, _ = field_from_item(item)
            if name and (not isinstance(item, dict) or (item.get("required", True) and not item.get("optional", False))):
                required.add(name)
        return required
    return set(fields)


def inventory(input_root: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if not input_root.is_dir():
        return records
    for path in sorted(p for p in input_root.rglob("*") if p.is_file()):
        digest = hashlib.sha256()
        size = 0
        with path.open("rb") as handle:
            while True:
                block = handle.read(1024 * 1024)
                if not block:
                    break
                size += len(block)
                digest.update(block)
        records.append({
            "path": str(path.relative_to(input_root)),
            "size_bytes": size,
            "sha256": digest.hexdigest(),
            "suffix": path.suffix.lower(),
        })
    return records


def initialize(args: argparse.Namespace) -> int:
    case = read_json(args.case)
    identifier = case_identifier(case)
    contract = output_contract(case)
    fields = contract_fields(contract)
    result: OrderedDict[str, Any] = OrderedDict()
    result["case_id"] = identifier
    for name, default in fields.items():
        if name != "case_id":
            result[name] = default
    # Standard workflow fields always start honestly, even when they are contract
    # properties with no declared default.
    result["status"] = "in_progress"
    result["artifacts"] = []
    result["sources"] = []
    result["uncertainty"] = ["Result scaffold initialized; processing has not completed."]
    result["change_records"] = []
    result["validation"] = {"status": "pending", "errors": [], "warnings": []}
    if args.result.exists() and not args.force:
        raise ValueError(f"refusing to overwrite existing result without --force: {args.result}")
    write_json(args.result, result)
    records = inventory(args.input_root)
    write_json(args.inventory, {"input_root": str(args.input_root), "files": records})
    print(json.dumps({
        "status": "initialized",
        "case_id": identifier,
        "contract_field_count": len(fields),
        "contract_fields": list(fields),
        "input_file_count": len(records),
        "result": str(args.result),
        "inventory": str(args.inventory),
        "warning": "case_id is null; inspect the actual case structure" if identifier is None else None,
    }, ensure_ascii=False, indent=2))
    return 0 if identifier is not None else 2


def resolve_artifact(root: Path, value: str) -> Path:
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = root / candidate
    root_resolved = root.resolve()
    candidate_resolved = candidate.resolve()
    try:
        candidate_resolved.relative_to(root_resolved)
    except ValueError as exc:
        raise ValueError(f"artifact path escapes output root: {value}") from exc
    return candidate_resolved


def check(args: argparse.Namespace) -> int:
    case = read_json(args.case)
    result = read_json(args.result)
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(result, dict):
        raise ValueError("result.json must contain a JSON object")
    expected_id = case_identifier(case)
    if expected_id is None:
        errors.append("case identifier could not be determined from case.json")
    elif result.get("case_id") != expected_id:
        errors.append(f"case_id mismatch: expected {expected_id!r}, found {result.get('case_id')!r}")
    fields = contract_fields(output_contract(case))
    required = required_fields(output_contract(case), fields)
    for name in fields:
        if name not in result:
            # The task requires every original field to remain present. Optional
            # fields may stay null, but may not disappear from the JSON object.
            errors.append(f"missing original output_contract field: {name}")
        elif name in required and result.get(name) is None and result.get("status") == "completed":
            errors.append(f"completed result has null required output_contract field: {name}")
    status = result.get("status")
    if status not in {"completed", "partial", "failed"}:
        errors.append("final status must be one of completed, partial, failed")
    uncertainty = result.get("uncertainty")
    if not isinstance(uncertainty, list):
        errors.append("uncertainty must be a list; use an empty list when none remain")
    elif status in {"partial", "failed"} and not uncertainty:
        errors.append("partial/failed result must explain its limits in uncertainty")
    artifacts = result.get("artifacts")
    if not isinstance(artifacts, list):
        errors.append("artifacts must be a list")
        artifacts = []
    seen_paths: set[str] = set()
    for index, artifact in enumerate(artifacts):
        if not isinstance(artifact, dict):
            errors.append(f"artifacts[{index}] must be an object")
            continue
        value = artifact.get("path") or artifact.get("file")
        if not isinstance(value, str) or not value.strip():
            errors.append(f"artifacts[{index}] lacks a path")
            continue
        try:
            path = resolve_artifact(args.output_root, value)
        except ValueError as exc:
            errors.append(str(exc))
            continue
        normalized = str(path.relative_to(args.output_root.resolve()))
        if normalized in seen_paths:
            warnings.append(f"duplicate artifact path: {normalized}")
        seen_paths.add(normalized)
        if not path.is_file() or path.stat().st_size == 0:
            errors.append(f"artifact is missing or empty: {normalized}")
        if artifact.get("sha256"):
            digest = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""
            if digest != artifact["sha256"]:
                errors.append(f"artifact sha256 mismatch: {normalized}")
    if status == "completed" and not artifacts:
        errors.append("completed result contains no artifacts")
    sources = result.get("sources")
    if not isinstance(sources, list):
        errors.append("sources must be a list")
    elif status == "completed" and not sources:
        errors.append("completed scientific figure must declare at least one source")
    if not isinstance(result.get("change_records"), list):
        errors.append("change_records must be a list")
    validation = result.get("validation")
    if not isinstance(validation, dict):
        errors.append("validation must be an object containing actual check results")
    else:
        validation_status = validation.get("status")
        if status == "completed" and validation_status in {"pending", "fail", "failed", "error"}:
            errors.append(f"completed result has non-passing validation status: {validation_status}")
        if validation_status is None:
            warnings.append("validation object has no summary status; retain detailed checks")
    suffixes = {Path(item).suffix.lower() for item in seen_paths}
    if status == "completed" and ".svg" not in suffixes:
        warnings.append("no SVG artifact declared; confirm the contract did not require an editable diagram")
    if status == "completed" and not suffixes.intersection({".png", ".pdf"}):
        errors.append("completed result lacks a real PNG/PDF rendered preview")
    report = {"status": "pass" if not errors else "fail", "errors": errors, "warnings": warnings,
              "contract_field_count": len(fields), "artifact_count": len(artifacts)}
    if args.report:
        write_json(args.report, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if errors else 0


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="write an honest result scaffold and input inventory")
    init.add_argument("--case", type=Path, default=Path("/input/case.json"))
    init.add_argument("--input-root", type=Path, default=Path("/input"))
    init.add_argument("--result", type=Path, default=Path("/app/output/result.json"))
    init.add_argument("--inventory", type=Path, default=Path("/app/work/input_inventory.json"))
    init.add_argument("--force", action="store_true")
    init.set_defaults(function=initialize)
    check_parser = commands.add_parser("check", help="check final contract coverage and artifact paths")
    check_parser.add_argument("--case", type=Path, default=Path("/input/case.json"))
    check_parser.add_argument("--result", type=Path, default=Path("/app/output/result.json"))
    check_parser.add_argument("--output-root", type=Path, default=Path("/app/output"))
    check_parser.add_argument("--report", type=Path)
    check_parser.set_defaults(function=check)
    return root


def main() -> int:
    args = parser().parse_args()
    try:
        return args.function(args)
    except (ValueError, OSError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
