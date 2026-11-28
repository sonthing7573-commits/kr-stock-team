"""기술적 분석 (미국 봇 규칙과 동일한 크로스·RSI + 한국용 참고 점수)."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

import config


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def rsi(close: pd.Series, period: int = config.RSI_PERIOD) -> pd.Series:
    """Wilder 방식 RSI."""
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    return out.where(avg_loss != 0, 100.0)


def ma_diff(close: pd.Series, short: int = config.SHORT_MA, long: int = config.LONG_MA) -> pd.Series:
    return sma(close, short) - sma(close, long)


def trend_state(close: pd.Series) -> str | None:
    d = ma_diff(close).dropna()
    if d.empty:
        return None
    return "up" if d.iloc[-1] > 0 else "down"


def cross_series(close: pd.Series) -> pd.Series:
    """+1 = 골든크로스, -1 = 데드크로스, 0 = 없음 (해당 봉 종가 기준)."""
    d = ma_diff(close)
    prev = d.shift(1)
    golden = (d > 0) & (prev <= 0)
    dead = (d < 0) & (prev >= 0)
    out = pd.Series(0, index=close.index)
    out[golden] = 1
    out[dead] = -1
    return out


def last_cross(close: pd.Series) -> tuple[str | None, int | None, str | None]:
    """(현재 상태, 며칠 전, 종류). 며칠 전 0 = 마지막 봉에서 크로스."""
    state = trend_state(close)
    cs = cross_series(close)
    idx = np.flatnonzero(cs.values != 0)
    if state is None or len(idx) == 0:
        return state, None, None
    i = idx[-1]
    kind = "golden" if cs.values[i] == 1 else "dead"
    return state, int(len(cs) - 1 - i), kind


def _band(x: float, bands: list[tuple[float, int]], default: int) -> int:
    for threshold, pts in bands:
        if x >= threshold:
            return pts
    return default


def tech_features(df: pd.DataFrame) -> dict:
    close, vol = df["Close"], df["Volume"]
    state, days_ago, kind = last_cross(close)
    r = rsi(close)
    s200 = sma(close, config.LONG_MA)
    feats = {
        "close": float(close.iloc[-1]),
        "date": pd.Timestamp(close.index[-1]).strftime("%Y-%m-%d"),
        "state": state, "cross_kind": kind, "cross_days_ago": days_ago,
        "rsi": round(float(r.iloc[-1]), 1) if not math.isnan(r.iloc[-1]) else None,
        "sma50": round(float(sma(close, config.SHORT_MA).iloc[-1]), 1) if len(close) >= config.SHORT_MA else None,
        "sma200": round(float(s200.iloc[-1]), 1) if len(close) >= config.LONG_MA else None,
    }
    v60 = vol.tail(60).mean()
    feats["vol_ratio"] = round(float(vol.tail(5).mean() / v60), 2) if v60 else None
    feats["pct_of_52w_high"] = round(float(close.iloc[-1] / close.tail(252).max()), 3)
    if len(s200.dropna()) > 20:
        feats["sma200_slope_20d"] = round(float(s200.iloc[-1] / s200.iloc[-21] - 1), 4)
    else:
        feats["sma200_slope_20d"] = None
    feats["avg_value_20d"] = float((close * vol).tail(20).mean())
    return feats


def tech_score(f: dict) -> int:
    """참고용 기술 점수 0~100. 신호(크로스)를 바꾸지 않고 후보 순서만 정해요."""
    pts = 0
    d = f.get("cross_days_ago")
    pts += {0: 20, 1: 17, 2: 14}.get(d, 8 if d is not None and d < 10 else 0)
    r = f.get("rsi")
    if r is not None:
        if r > config.OVERHEAT_RSI:
            pts += 0
        elif 50 <= r <= 70:
            pts += 20
        elif 40 <= r < 50 or 70 < r <= 75:
            pts += 12
        else:
            pts += 5
    vr = f.get("vol_ratio")
    if vr is not None:
        pts += _band(vr, [(1.5, 20), (1.1, 14), (0.9, 8)], 4)
    h = f.get("pct_of_52w_high")
    if h is not None:
        pts += _band(h, [(0.95, 20), (0.85, 14), (0.70, 8)], 3)
    sl = f.get("sma200_slope_20d")
    if sl is not None:
        pts += 20 if sl > 0 else (10 if sl > -0.01 else 0)
    return int(pts)


def flow_features(flow: pd.DataFrame | None, avg_value_20d: float) -> dict | None:
    """외국인+기관 순매수 합계와, 20일 평균 거래대금 대비 비율."""
    if flow is None or flow.empty or not avg_value_20d:
        return None
    both = flow["foreign"] + flow["inst"]
    out = {}
    for n in config.FLOW_DAYS:
        tail = flow.tail(n)
        out[f"foreign_{n}d"] = int(tail["foreign"].sum())
        out[f"inst_{n}d"] = int(tail["inst"].sum())
        out[f"net_{n}d_ratio"] = round(float(both.tail(n).sum() / avg_value_20d), 2)
    r = out[f"net_{config.FLOW_DAYS[-1]}d_ratio"]
    out["flow_score"] = _band(r, [(2.0, 100), (0.5, 75), (0.0, 55), (-0.5, 35)], 15)
    return out


def take_profit_hint(entry_price: float, f: dict) -> bool:
    r = f.get("rsi")
    return (r is not None and entry_price > 0
            and f["close"] / entry_price - 1 >= config.TAKE_PROFIT_PCT
            and r >= config.TAKE_PROFIT_RSI)
