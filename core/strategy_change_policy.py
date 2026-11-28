"""Hard policy gate for user-approved strategy configuration changes."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Iterable


CHANGE_POLICY_FILE = "data/analytics/strategy_change_policy.json"


def _load_policy() -> dict:
    try:
        with open(CHANGE_POLICY_FILE, "r", encoding="utf-8") as handle:
            value = json.load(handle)
        return value if isinstance(value, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def require_human_strategy_change_approval(
    *,
    strategies: Iterable[str],
    change_description: str,
    approval_token: str | None = None,
) -> dict:
    """Return a safe deny result unless a valid user approval token is supplied."""
    import core.settings as settings

    policy = _load_policy()
    normalized = sorted(
        str(strategy or "").strip().upper()
        for strategy in strategies
        if str(strategy or "").strip()
    )
    if not normalized:
        return {
            "allowed": False,
            "reason": "NO_STRATEGIES_SPECIFIED",
            "requested_change": change_description,
        }

    configured_locked = bool(
        getattr(settings, "STRATEGY_POLICY_LOCKED", True)
        and getattr(settings, "STRATEGY_CHANGE_APPROVAL_REQUIRED", True)
    )
    file_locked = policy.get("change_approval_required") is True
    if not configured_locked or not file_locked:
        return {
            "allowed": False,
            "reason": "STRATEGY_LOCK_POLICY_MISSING",
            "requested_change": change_description,
        }

    expected_token = str(policy.get("approval_token") or "")
    supplied_token = str(approval_token or "")
    if not supplied_token or supplied_token != expected_token:
        return {
            "allowed": False,
            "reason": "HUMAN_APPROVAL_REQUIRED",
            "strategies": normalized,
            "requested_change": change_description,
        }

    if bool(getattr(settings, "STRATEGY_AUTO_MUTATION_ENABLED", False)):
        return {
            "allowed": False,
            "reason": "AUTO_MUTATION_DISABLED_POLICY_VIOLATION",
            "strategies": normalized,
            "requested_change": change_description,
        }

    return {
        "allowed": True,
        "reason": "HUMAN_APPROVAL_TOKEN_ACCEPTED",
        "strategies": normalized,
        "requested_change": change_description,
        "approved_at": policy.get("approved_at"),
    }


def strategy_change_gate(
    *,
    strategies: Iterable[str],
    change_description: str,
) -> dict:
    """Convenience deny-by-default gate for runtime or test mutation calls."""
    return require_human_strategy_change_approval(
        strategies=strategies,
        change_description=change_description,
    )
