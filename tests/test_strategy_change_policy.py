from core.strategy_change_policy import (
    require_human_strategy_change_approval,
    strategy_change_gate,
)


def test_strategy_changes_require_personal_approval():
    result = strategy_change_gate(
        strategies=["DAILY", "IMPULSE_RETEST"],
        change_description="Change stop or entry thresholds",
    )

    assert result["allowed"] is False
    assert result["reason"] == "HUMAN_APPROVAL_REQUIRED"


def test_approved_token_can_authorize_an_explicit_change():
    result = require_human_strategy_change_approval(
        strategies=["DAILY"],
        change_description="Test a hypothetical threshold change",
        approval_token="USER-APPROVED-2026-11-28",
    )

    assert result["allowed"] is True
    assert result["reason"] == "HUMAN_APPROVAL_TOKEN_ACCEPTED"
