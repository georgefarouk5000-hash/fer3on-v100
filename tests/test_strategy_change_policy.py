from core.strategy_change_policy import (
    require_human_strategy_change_approval,
    strategy_change_gate,
)


def test_strategy_change_is_denied_without_personal_token():
    result = strategy_change_gate(
        strategies=["DAILY", "IMPULSE_RETEST"],
        change_description="Modify SL or entry threshold",
    )
    assert result["allowed"] is False
    assert result["reason"] == "HUMAN_APPROVAL_REQUIRED"


def test_explicit_personal_token_authorizes_review_only():
    result = require_human_strategy_change_approval(
        strategies=["DAILY"],
        change_description="Review a hypothetical threshold change",
        approval_token="USER-APPROVED-2026-11-28",
    )
    assert result["allowed"] is True
