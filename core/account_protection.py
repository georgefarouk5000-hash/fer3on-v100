from core.trading_execution import trading_execution_status


def check_account_execution_available():
    allowed, reason = trading_execution_status()
    if not allowed:
        print(f"🛑 ACCOUNT EXECUTION UNAVAILABLE | {reason}")
    return allowed