from datetime import datetime, timezone
from types import SimpleNamespace


def test_minute_report_accepts_weekly_market_close_state(monkeypatch, capsys):
    import main

    monkeypatch.setattr(main, "_mt5_utc_offset_seconds", 0)
    monkeypatch.setattr(main, "MT5_AVAILABLE", True)
    monkeypatch.setattr(main, "log_decision", lambda record: True)

    main._print_minute_report(
        counter=1,
        now=datetime(2026, 11, 12, 1, 0, tzinfo=timezone.utc),
        tick=SimpleNamespace(
            bid=3982.90,
            ask=3983.11,
            time=1794445200,
        ),
        tick_error=None,
        symbol_info=None,
        weekly_market_close_blocked=True,
        observed_tick_age_seconds=0,
    )

    assert "market_status=MARKET_CLOSED_WEEKLY" in capsys.readouterr().out
