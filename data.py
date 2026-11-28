"""데이터 수집: 일봉(무료, 네이버 차트 via FinanceDataReader)과 수급(선택, pykrx).

- 네이버 차트는 수정주가 기준이에요. 분할·배당 조정이 과거 값에 반영될 수 있어서
  매번 전체를 다시 받고, 실패하면 마지막 캐시(data_cache/<코드>.csv)를 써요.
- 장중에 실행하면 오늘 봉은 아직 미완성이라 버려요 (종가 확정 후에만 신호).
"""
from __future__ import annotations

import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

import config

KST = ZoneInfo(config.TIMEZONE)
COLS = ["Open", "High", "Low", "Close", "Volume"]


def now_kst() -> datetime:
    return datetime.now(KST)


def drop_incomplete_bar(df: pd.DataFrame, now: datetime | None = None) -> pd.DataFrame:
    """장 마감 + 여유 시간 전이면 오늘 날짜 봉을 버려요."""
    if df.empty:
        return df
    now = now or now_kst()
    last = pd.Timestamp(df.index[-1]).date()
    hh, mm = config.SAFE_AFTER_CLOSE_HHMM
    if last == now.date() and (now.hour, now.minute) < (hh, mm):
        return df.iloc[:-1]
    if last > now.date():  # 시계가 이상하면 미래 봉 제거
        return df[df.index.date <= now.date()]
    return df


def _cache_path(code: str):
    return config.CACHE_DIR / f"{code}.csv"


def _fetch_fdr(code: str, start: str) -> pd.DataFrame:
    import FinanceDataReader as fdr

    df = fdr.DataReader(code, start)
    if df is None or df.empty:
        return pd.DataFrame(columns=COLS)
    df = df[[c for c in COLS if c in df.columns]].copy()
    df.index = pd.to_datetime(df.index)
    return df[~df.index.duplicated()].sort_index()


def get_ohlcv(code: str, start: str = config.HISTORY_START, refresh: bool = True,
              now: datetime | None = None) -> pd.DataFrame:
    config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = _cache_path(code)
    df = None
    if refresh:
        try:
            df = _fetch_fdr(code, start)
            if not df.empty:
                df.to_csv(path)
        except Exception as e:
            print(f"[data] {code} 다운로드 실패, 캐시 사용: {e}")
            df = None
    if df is None or df.empty:
        if path.exists():
            df = pd.read_csv(path, index_col=0, parse_dates=True)
        else:
            return pd.DataFrame(columns=COLS)
    return drop_incomplete_bar(df, now)


def get_many(codes: list[str], start: str = config.HISTORY_START, refresh: bool = True,
             pause: float = 0.05, now: datetime | None = None) -> dict[str, pd.DataFrame]:
    out = {}
    for i, c in enumerate(codes, 1):
        out[c] = get_ohlcv(c, start, refresh=refresh, now=now)
        if refresh and pause:
            time.sleep(pause)
        if i % 50 == 0:
            print(f"[data] {i}/{len(codes)}")
    return out


def get_flow(code: str, end: datetime | None = None, days: int = 30) -> pd.DataFrame | None:
    """외국인·기관 순매수 금액(원). KRX 계정이 없으면 None."""
    if not config.USE_FLOW:
        return None
    try:
        from pykrx import stock

        end = end or now_kst()
        start = end - pd.Timedelta(days=days * 2)
        df = stock.get_market_trading_value_by_date(start.strftime("%Y%m%d"),
                                                    end.strftime("%Y%m%d"), code)
        if df is None or df.empty:
            return None
        return df.rename(columns={"기관합계": "inst", "외국인합계": "foreign", "개인": "retail"})
    except Exception as e:
        print(f"[data] {code} 수급 실패: {e}")
        return None
