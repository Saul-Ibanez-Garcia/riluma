#!/usr/bin/env python3
"""Validate Riluma's persistent work-continuity state using only the stdlib."""
from __future__ import annotations
import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

SHA_RE = re.compile(r"^[0-9a-f]{40}$")
DELIVERY_STATUSES = {"merged", "complete", "released"}
ACTIVE_STATUSES = {"in_progress", "review", "blocked", "none"}
FOCUS_STATUSES = {"next", "in_progress", "blocked", "done"}
CI_STATUSES = {"queued", "in_progress", "success", "failure", "cancelled", "unknown", "not_run"}


def _is_mapping(value: Any) -> bool:
    return isinstance(value, dict)


def validate_state(state: Any) -> list[str]:
    """Return validation errors; an empty list means the state is usable."""
    errors: list[str] = []
    if not _is_mapping(state):
        return ["El estado raíz debe ser un objeto JSON."]
    required = {
        "schema_version", "updated_at_utc", "repository", "default_branch",
        "baseline", "last_delivery", "active_delivery", "current_focus",
        "next_actions", "known_constraints", "open_pull_requests", "resume_rules",
    }
    missing = sorted(required - set(state))
    if missing:
        errors.append("Faltan claves raíz: " + ", ".join(missing))
    if state.get("schema_version") != 1:
        errors.append("schema_version debe ser 1.")
    if not isinstance(state.get("repository"), str) or not state.get("repository", "").strip():
        errors.append("repository debe ser una cadena no vacía.")
    if state.get("default_branch") != "main":
        errors.append("default_branch debe ser 'main'.")
    timestamp = state.get("updated_at_utc")
    if not isinstance(timestamp, str):
        errors.append("updated_at_utc debe ser ISO-8601.")
    else:
        try:
            datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        except ValueError:
            errors.append("updated_at_utc no es ISO-8601 válido.")
    baseline = state.get("baseline")
    if not _is_mapping(baseline):
        errors.append("baseline debe ser un objeto.")
    elif not SHA_RE.fullmatch(str(baseline.get("main_sha", ""))):
        errors.append("baseline.main_sha debe ser un SHA Git de 40 caracteres hexadecimales.")
    last = state.get("last_delivery")
    if not _is_mapping(last):
        errors.append("last_delivery debe ser un objeto.")
    else:
        if last.get("status") not in DELIVERY_STATUSES:
            errors.append("last_delivery.status debe indicar una entrega fusionada/completa.")
        for field in ("id", "title", "implementation_commit", "merge_commit"):
            if not isinstance(last.get(field), str) or not last.get(field, "").strip():
                errors.append(f"last_delivery.{field} debe ser una cadena no vacía.")
        for field in ("implementation_commit", "merge_commit"):
            if not SHA_RE.fullmatch(str(last.get(field, ""))):
                errors.append(f"last_delivery.{field} no es un SHA válido.")
        if not isinstance(last.get("summary"), list) or not last.get("summary"):
            errors.append("last_delivery.summary debe contener al menos un elemento.")
        validation = last.get("validation")
        if not _is_mapping(validation):
            errors.append("last_delivery.validation debe ser un objeto.")
        elif validation.get("ci_status") not in CI_STATUSES:
            errors.append("last_delivery.validation.ci_status no es admitido.")
    active = state.get("active_delivery")
    if not _is_mapping(active):
        errors.append("active_delivery debe ser un objeto.")
    else:
        if active.get("status") not in ACTIVE_STATUSES:
            errors.append("active_delivery.status no es admitido.")
        if active.get("status") in {"in_progress", "review"}:
            for field in ("title", "branch"):
                if not isinstance(active.get(field), str) or not active.get(field, "").strip():
                    errors.append(f"active_delivery.{field} es obligatorio.")
        pr_number = active.get("pull_request")
        if pr_number is not None and (type(pr_number) is not int or pr_number <= 0):
            errors.append("active_delivery.pull_request debe ser entero positivo o null.")
    focus = state.get("current_focus")
    if not _is_mapping(focus):
        errors.append("current_focus debe ser un objeto.")
    else:
        for field in ("id", "title", "priority"):
            if not isinstance(focus.get(field), str) or not focus.get(field, "").strip():
                errors.append(f"current_focus.{field} debe ser una cadena no vacía.")
        if focus.get("status") not in FOCUS_STATUSES:
            errors.append("current_focus.status no es admitido.")
    actions = state.get("next_actions")
    if not isinstance(actions, list) or not actions:
        errors.append("next_actions debe contener al menos una tarea.")
    else:
        seen: set[str] = set()
        for index, action in enumerate(actions):
            prefix = f"next_actions[{index}]"
            if not _is_mapping(action):
                errors.append(f"{prefix} debe ser un objeto.")
                continue
            for field in ("id", "title", "goal"):
                if not isinstance(action.get(field), str) or not action.get(field, "").strip():
                    errors.append(f"{prefix}.{field} debe ser una cadena no vacía.")
            action_id = str(action.get("id", ""))
            if action_id in seen:
                errors.append(f"ID duplicado en next_actions: {action_id}.")
            seen.add(action_id)
            if not isinstance(action.get("acceptance_criteria"), list) or not action.get("acceptance_criteria"):
                errors.append(f"{prefix}.acceptance_criteria debe incluir criterios verificables.")
    for key in ("known_constraints", "open_pull_requests", "resume_rules"):
        if not isinstance(state.get(key), list):
            errors.append(f"{key} debe ser una lista.")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=Path(__file__).resolve().parents[1] / "docs" / "WORK_STATE.json")
    args = parser.parse_args(argv)
    try:
        data = json.loads(args.state.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: no se pudo leer {args.state}: {exc}", file=sys.stderr)
        return 2
    errors = validate_state(data)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(f"OK: estado de continuidad válido ({args.state}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
