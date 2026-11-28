"""코스피 200 크로스 전략 백테스트 (한국 비용 구조).

방식 (미국 봇과 같은 sleeve 방식):
- 초기 자금을 종목 수만큼 똑같이 나눠 종목마다 독립적으로 운용하고 합쳐요.
- 신호는 종가로 확정하고, 다음 날 시가에 체결해요.
- "새 크로스만 산다": 시작 시점에 이미 상승 추세인 종목은 다음 골든크로스까지 기다려요.
- 비용: 매수·매도 수수료 0.015%, 슬리피지 0.05%, 매도 시 거래세+농특세 0.20%.
  소액주주 국내주식 양도세는 없음으로 처리해요.
- sleeve 금액이 작아서 소수점 주식으로 계산해요 (방식끼리 비교하는 용도예요).

사용법:
  python backtest.py                 캐시가 있으면 캐시 사용, 없으면 다운로드
  python backtest.py --refresh       새로 다운로드
  python backtest.py --pit           (KRX 계정 필요) 시점별 코스피 200 구성 종목만 진입 허용
"""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

import config
import strategy

BUY_COST = config.BT_COMMISSION + config.BT_SLIPPAGE
SELL_COST = config.BT_COMMISSION + config.BT_SLIPPAGE + config.BT_SELL_TAX


@dataclass
class SleeveResult:
    equity: pd.Series
    trades: list = field(default_factory=list)  # 완료된 거래의 순수익률


def simulate(df: pd.DataFrame, capital: float, start: str = config.BT_START, take_profit: bool = False,
             allowed=None) -> SleeveResult:
    """한 종목 sleeve 시뮬레이션. allowed(date)->bool 이면 그날 신호로만 진입 허용."""
    close_all = df["Close"]
    cs_all = strategy.cross_series(close_all)
    rsi_all = strategy.rsi(close_all)
    mask = df.index >= pd.Timestamp(start)
    d = df.loc[mask]
    if d.empty:
        return SleeveResult(pd.Series(dtype=float))
    o, c = d["Open"].to_numpy(float), d["Close"].to_numpy(float)
    o = np.where(np.isfinite(o) & (o > 0), o, c)  # 시가 결측이면 종가로
    cs, rs, dates = cs_all[mask].to_numpy(), rsi_all[mask].to_numpy(), d.index

    cash, shares, cost_basis, proceeds, entry_px, half = capital, 0.0, 0.0, 0.0, 0.0, False
    pending, trades = None, []
    eq = np.empty(len(d))
    for i in range(len(d)):
        if pending:
            px = o[i]
            if pending == "buy":
                entry_px = px * (1 + BUY_COST)
                shares, cost_basis, proceeds, half = cash / entry_px, cash, 0.0, False
                cash = 0.0
            elif pending == "sell":
                proceeds += shares * px * (1 - SELL_COST)
                cash += shares * px * (1 - SELL_COST)
                trades.append(proceeds / cost_basis - 1)
                shares = 0.0
            elif pending == "half":
                q = shares / 2
                proceeds += q * px * (1 - SELL_COST)
                cash += q * px * (1 - SELL_COST)
                shares -= q
                half = True
            pending = None
        eq[i] = cash + shares * c[i]
        if i == len(d) - 1:
            break
        if shares == 0 and cs[i] == 1 and (allowed is None or allowed(dates[i])):
            pending = "buy"
        elif shares > 0 and cs[i] == -1:
            pending = "sell"
        elif (take_profit and shares > 0 and not half and np.isfinite(rs[i])
              and c[i] / entry_px - 1 >= config.TAKE_PROFIT_PCT and rs[i] >= config.TAKE_PROFIT_RSI):
            pending = "half"
    return SleeveResult(pd.Series(eq, index=dates), trades)


def buy_hold(df: pd.DataFrame, capital: float, start: str = config.BT_START) -> pd.Series:
    d = df.loc[df.index >= pd.Timestamp(start)]
    if d.empty:
        return pd.Series(dtype=float)
    px = d["Open"].iloc[0] if d["Open"].iloc[0] > 0 else d["Close"].iloc[0]
    sh = capital / (px * (1 + BUY_COST))
    return d["Close"] * sh


def combine(sleeves: list[pd.Series], capital_each: float, calendar: pd.DatetimeIndex) -> pd.Series:
    """상장 전에는 현금(capital_each), 거래정지·상폐 후에는 마지막 값 유지."""
    total = pd.Series(0.0, index=calendar)
    for s in sleeves:
        if s.empty:
            total += capital_each
            continue
        aligned = s.reindex(calendar).ffill().fillna(capital_each)
        total += aligned
    return total


def metrics(eq: pd.Series) -> dict:
    eq = eq.dropna()
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    cagr = (eq.iloc[-1] / eq.iloc[0]) ** (1 / years) - 1 if years > 0 else 0.0
    mdd = float((eq / eq.cummax() - 1).min())
    return {"cagr": float(cagr), "mdd": mdd, "final": float(eq.iloc[-1])}


def pit_allowed_factory(snapshots: dict[str, set[str]]):
    """{'YYYYMMDD': codes} → code별 allowed(date) 함수 생성기."""
    keys = sorted(snapshots)
    stamps = [pd.Timestamp(k) for k in keys]

    def for_code(code):
        def allowed(dt):
            j = np.searchsorted(stamps, dt, side="right") - 1
            return j >= 0 and code in snapshots[keys[j]]
        return allowed
    return for_code


def run_backtest(prices: dict[str, pd.DataFrame], bench: pd.DataFrame | None = None,
                 capital: float = config.BT_INITIAL_CAPITAL, start: str = config.BT_START,
                 allowed_for=None) -> dict:
    prices = {k: v for k, v in prices.items() if len(v) > config.LONG_MA}
    n = len(prices)
    each = capital / n
    cal = sorted(set().union(*[df.index[df.index >= pd.Timestamp(start)] for df in prices.values()]))
    cal = pd.DatetimeIndex(cal)

    variants = {"골든크로스 매수 → 데드크로스 매도": False, "+ 절반 익절 (+30% & RSI 70)": True}
    curves, results = {}, []
    for label, tp in variants.items():
        res = [simulate(df, each, start, take_profit=tp,
                        allowed=allowed_for(code) if allowed_for else None) for code, df in prices.items()]
        eq = combine([r.equity for r in res], each, cal)
        trades = [t for r in res for t in r.trades]
        m = metrics(eq)
        m.update(label=label, trades=len(trades),
                 win_rate=f"{np.mean([t > 0 for t in trades]):.0%}" if trades else "-")
        curves[label] = eq
        results.append(m)

    bh = combine([buy_hold(df, each, start) for df in prices.values()], each, cal)
    m = metrics(bh); m.update(label="(참고) 같은 종목 동일비중 보유", trades=n, win_rate="-")
    curves[m["label"]] = bh; results.append(m)

    if bench is not None and not bench.empty:
        b = buy_hold(bench, capital, start).reindex(cal).ffill().dropna()
        if not b.empty:
            m = metrics(b); m.update(label="(참고) KODEX 200 보유", trades=1, win_rate="-")
            curves[m["label"]] = b; results.append(m)
    return {"results": results, "curves": pd.DataFrame(curves), "n": n,
            "period": f"{cal[0]:%Y-%m-%d} ~ {cal[-1]:%Y-%m-%d}"}


def save_outputs(bt: dict, note: str) -> None:
    config.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    bt["curves"].to_csv(config.REPORTS_DIR / "kr_backtest_equity.csv", encoding="utf-8-sig")
    summary = {"period": bt["period"], "note": note, "results": bt["results"]}
    (config.REPORTS_DIR / "kr_backtest_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib import font_manager
        have = {f.name for f in font_manager.fontManager.ttflist}
        plt.rcParams["font.family"] = next((f for f in ("AppleGothic", "Apple SD Gothic Neo", "NanumGothic",
                                                        "Malgun Gothic") if f in have), "DejaVu Sans")
        plt.rcParams["axes.unicode_minus"] = False
        ax = (bt["curves"] / bt["curves"].iloc[0]).plot(figsize=(10, 5), logy=True, linewidth=1.2)
        ax.set_title(f"코스피 200 크로스 전략 ({bt['period']})"); ax.set_ylabel("배수 (로그)")
        ax.grid(alpha=.3); plt.tight_layout(); plt.savefig(config.REPORTS_DIR / "kr_backtest.png", dpi=130)
        plt.close()
    except Exception as e:
        print("[backtest] 차트 생략:", e)


def main(argv=None):
    import data
    import universe

    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--pit", action="store_true", help="시점별 코스피 200 구성 종목 (KRX 계정 필요)")
    a = ap.parse_args(argv)

    uni, source = universe.get_universe(refresh=a.refresh or not universe.UNIVERSE_CACHE.exists())
    codes = list(uni["code"])
    allowed_for = None
    note = f"종목: {source} 현재 구성 → 생존자 편향 있음. 방식끼리 비교용."
    if a.pit:
        if not config.USE_FLOW:
            raise SystemExit("--pit은 .env에 KRX_ID/KRX_PW(무료 KRX 회원)가 필요해요.")
        dates = [f"{y}{md}" for y in range(int(config.BT_START[:4]), pd.Timestamp.today().year + 1)
                 for md in ("0615", "1215")]
        snaps = universe.pit_constituents(dates)
        codes = sorted(set().union(*snaps.values()))
        allowed_for = pit_allowed_factory(snaps)
        note = "종목: 시점별 코스피 200 (상장폐지 종목은 가격이 없으면 빠져서 편향이 일부 남아요)."

    prices = data.get_many(codes, refresh=a.refresh)
    missing = [c for c, df in prices.items() if df.empty]
    if missing and not a.refresh:  # 캐시가 없는 종목만 새로 받기
        print(f"[backtest] 캐시 없는 {len(missing)}개 다운로드")
        prices.update(data.get_many(missing, refresh=True))
    prices = {c: df for c, df in prices.items() if not df.empty}
    bench = data.get_ohlcv(config.BENCHMARK, refresh=True)
    bt = run_backtest(prices, bench, allowed_for=allowed_for)
    note += f" 종목 {bt['n']}개, 거래세 {config.BT_SELL_TAX:.2%}, 수수료·슬리피지 각 {config.BT_COMMISSION + config.BT_SLIPPAGE:.3%}."
    save_outputs(bt, note)
    print(bt["period"], note)
    for r in bt["results"]:
        print(f"  {r['label']:<32} 연 {r['cagr']:6.1%}  MDD {r['mdd']:6.1%}  거래 {r['trades']}  승률 {r['win_rate']}")


if __name__ == "__main__":
    main()
