import numpy as np
import pandas as pd
import pytest

import backtest
import config


def _df(closes, start="2020-01-01"):
    idx = pd.bdate_range(start, periods=len(closes))
    c = np.asarray(closes, float)
    return pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1}, index=idx)


def _cross_path():
    # 250일 하락 → 250일 상승 → 250일 하락: 골든 1회, 데드 1회
    return np.r_[np.linspace(100, 60, 250), np.linspace(60, 140, 250), np.linspace(140, 50, 250)]


def test_one_round_trip_with_costs():
    df = _df(_cross_path())
    r = backtest.simulate(df, 1_000_000, start="2020-01-01")
    assert len(r.trades) == 1
    # 비용만큼 정확히 차감되는지: 거래 수익 = 매도가*(1-매도비용) / (매수가*(1+매수비용)) - 1
    import strategy
    cs = strategy.cross_series(df["Close"])
    gi, di = np.flatnonzero(cs.values == 1)[0], np.flatnonzero(cs.values == -1)[0]
    buy, sell = df["Open"].iloc[gi + 1], df["Open"].iloc[di + 1]
    expected = sell * (1 - backtest.SELL_COST) / (buy * (1 + backtest.BUY_COST)) - 1
    assert r.trades[0] == pytest.approx(expected)
    assert backtest.SELL_COST == pytest.approx(0.00015 + 0.0005 + 0.002)


def test_no_entry_if_already_uptrend_at_start():
    df = _df(_cross_path())
    import strategy
    gi = np.flatnonzero(strategy.cross_series(df["Close"]).values == 1)[0]
    start = df.index[gi + 5].strftime("%Y-%m-%d")   # 크로스 이후 시작 → 다음 골든크로스까지 대기
    r = backtest.simulate(df, 1_000_000, start=start)
    assert r.trades == [] and r.equity.iloc[-1] == pytest.approx(1_000_000)


def test_take_profit_half_sells_once():
    path = np.r_[np.linspace(100, 60, 250), np.linspace(60, 200, 250), np.linspace(200, 50, 250)]
    df = _df(path)
    base = backtest.simulate(df, 1_000_000)
    tp = backtest.simulate(df, 1_000_000, take_profit=True)
    assert len(tp.trades) == 1 and tp.trades[0] != pytest.approx(base.trades[0])


def test_pit_allowed_blocks_entry():
    df = _df(_cross_path())
    snaps = {"20200101": {"999999"}}
    allowed = backtest.pit_allowed_factory(snaps)("000001")
    r = backtest.simulate(df, 1_000_000, allowed=allowed)
    assert r.trades == []


def test_run_backtest_and_outputs():
    prices = {f"{i:06d}": _df(_cross_path() * (1 + i * 0.01)) for i in range(1, 4)}
    bench = _df(np.linspace(100, 150, 750))
    bt = backtest.run_backtest(prices, bench, start="2020-01-01")
    labels = [r["label"] for r in bt["results"]]
    assert len(labels) == 4 and "(참고) KODEX 200 보유" in labels
    assert all(-1 <= r["mdd"] <= 0 for r in bt["results"])
    backtest.save_outputs(bt, "test")
    assert (config.REPORTS_DIR / "kr_backtest_summary.json").exists()


def test_combine_cash_before_listing():
    cal = pd.bdate_range("2020-01-01", periods=5)
    s = pd.Series([110.0, 120.0], index=cal[3:])
    tot = backtest.combine([s], 100.0, cal)
    assert list(tot) == [100.0, 100.0, 100.0, 110.0, 120.0]
