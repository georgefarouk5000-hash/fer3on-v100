def test_smc_v3_entry_integration_imports_and_calls_entry_wrapper(monkeypatch):
    from core import smc_entry_v4
    from core.smc_v3_integration import compute_smc_v3_layer

    monkeypatch.setattr(
        smc_entry_v4,
        "check_smc_entry_sequence",
        lambda symbol, signal: (True, "B", {"grade_score": 70}),
    )

    result = compute_smc_v3_layer("XAUUSD", "SELL")

    assert result["confirmed"]
    assert result["grade"] == "B"
    assert result["entry_score"] == 70
