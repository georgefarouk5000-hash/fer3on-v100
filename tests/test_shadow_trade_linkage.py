import json
from pathlib import Path

from analytics.shadow_system_report import _actual_results_by_candidate
from core.analytics import analyze_trades


def test_actual_results_link_candidate_to_final_close(tmp_path: Path):
    ledger = tmp_path / "trade_events.jsonl"
    ledger.write_text(
        "\n".join([
            json.dumps({
                "event_type": "TRADE_OPENED",
                "correlation_id": "close-1",
                "candidate_id": "candidate-1",
            }),
            json.dumps({
                "event_type": "TRADE_CLOSED",
                "correlation_id": "close-1",
                "candidate_id": "candidate-1",
                "entry_cost_complete": True,
                "total_position_net_profit": 67.35,
            }),
        ]),
        encoding="utf-8",
    )

    actual, incomplete, malformed, read_error = _actual_results_by_candidate(
        str(ledger)
    )

    assert read_error is None
    assert malformed == 0
    assert incomplete == 0
    assert actual == {"candidate-1": {67.35}}


def test_partial_closes_do_not_create_shadow_outcomes(tmp_path: Path):
    ledger = tmp_path / "trade_events.jsonl"
    ledger.write_text(
        "\n".join([
            json.dumps({
                "event_type": "DECISION",
                "correlation_id": "close-1",
                "candidate_id": "candidate-1",
            }),
            json.dumps({
                "event_type": "TRADE_PARTIAL_CLOSE",
                "correlation_id": "close-1",
                "candidate_id": "candidate-1",
                "entry_cost_complete": True,
                "total_position_net_profit": 41.54,
            }),
        ]),
        encoding="utf-8",
    )

    actual, incomplete, malformed, read_error = _actual_results_by_candidate(
        str(ledger)
    )

    assert read_error is None
    assert malformed == 0
    assert incomplete == 0
    assert actual == {}


def test_daily_analyze_excludes_open_trades(tmp_path: Path, monkeypatch):
    import core.analytics as analytics_module

    csv_path = tmp_path / "trades.csv"
    csv_path.write_text(
        "build_id,result,profit\n"
        "FER3ON-FINAL-build1-MERGED-rearch-cert6,WIN,67.35\n"
        "FER3ON-FINAL-build1-MERGED-rearch-cert6,OPEN,0\n"
        "FER3ON-FINAL-build1-MERGED-rearch-cert6,LOSS,-25.56\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(analytics_module, "HISTORY_FILE", str(csv_path))

    report, metrics = analytics_module.analyze_trades()

    assert metrics["total_trades"] == 2
    assert metrics["total_profit"] == 41.79
    assert "2T" in report
