from __future__ import annotations
from copy import deepcopy
from tools.validate_work_state import validate_state


def valid_state() -> dict:
    sha = "a" * 40
    return {
        "schema_version": 1, "updated_at_utc": "2026-12-12T03:42:13Z",
        "repository": "Saul-Ibanez-Garcia/riluma", "default_branch": "main",
        "baseline": {"main_sha": sha},
        "last_delivery": {
            "id": "DELIVERY-1", "title": "Entrega", "status": "merged",
            "implementation_commit": sha, "merge_commit": sha, "summary": ["Prueba"],
            "validation": {"ci_status": "queued"},
        },
        "active_delivery": {"title": "Continuidad", "branch": "docs/continuity", "status": "in_progress", "pull_request": None},
        "current_focus": {"id": "FX-001", "title": "Motor de efectos", "priority": "P0", "status": "next"},
        "next_actions": [{
            "id": "FX-001", "title": "Modelo de efectos", "goal": "Persistir efectos.",
            "acceptance_criteria": ["Se serializa", "Tiene undo/redo"],
        }],
        "known_constraints": [], "open_pull_requests": [], "resume_rules": ["Leer el estado"],
    }


def test_work_state_accepts_complete_record():
    assert validate_state(valid_state()) == []


def test_work_state_rejects_invalid_main_sha():
    state = valid_state()
    state["baseline"]["main_sha"] = "not-a-sha"
    assert any("baseline.main_sha" in error for error in validate_state(state))


def test_work_state_rejects_missing_next_actions():
    state = valid_state()
    state["next_actions"] = []
    assert any("next_actions" in error for error in validate_state(state))


def test_work_state_rejects_duplicate_action_ids():
    state = valid_state()
    state["next_actions"].append(deepcopy(state["next_actions"][0]))
    assert any("ID duplicado" in error for error in validate_state(state))


def test_work_state_rejects_unmerged_last_delivery():
    state = valid_state()
    state["last_delivery"]["status"] = "in_progress"
    assert any("last_delivery.status" in error for error in validate_state(state))
