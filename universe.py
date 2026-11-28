"""종목 범위 (코스피 200).

1순위: KRX 계정(KRX_ID/KRX_PW)이 있으면 pykrx로 공식 코스피 200 구성 종목을 가져와요.
2순위: 없으면 FinanceDataReader의 코스피 상장 목록에서 시가총액 상위 200개를 써요.
       (우선주, 스팩, 리츠 제외. 실제 코스피 200과 대부분 겹치지만 완전히 같지는 않아요.)
네트워크가 실패하면 마지막으로 저장한 목록(state/universe.json)을 써요.
"""
from __future__ import annotations

import json
from datetime import date

import pandas as pd

import config

UNIVERSE_CACHE = config.STATE_DIR / "universe.json"
NAMES_PATH = config.STATE_DIR / "names.json"
KOSPI200_INDEX = "1028"


def _is_preferred(code: str) -> bool:
    return not code.endswith("0")


def filter_listing(df: pd.DataFrame, size: int = config.UNIVERSE_SIZE) -> pd.DataFrame:
    """FDR 상장 목록 → 시총 상위 N (우선주·스팩·리츠 제외)."""
    df = df.rename(columns={"Symbol": "Code"}).copy()
    df["Code"] = df["Code"].astype(str).str.zfill(6)
    if config.EXCLUDE_PREFERRED:
        df = df[~df["Code"].map(_is_preferred)]
    for kw in config.EXCLUDE_NAME_KEYWORDS:
        df = df[~df["Name"].astype(str).str.contains(kw)]
    if "Marcap" in df.columns:
        df = df.sort_values("Marcap", ascending=False)
    df = df.head(size)
    out = pd.DataFrame({"code": df["Code"].values, "name": df["Name"].values})
    out["marcap"] = df["Marcap"].values if "Marcap" in df.columns else None
    return out.reset_index(drop=True)


def _from_pykrx(on: str | None = None) -> pd.DataFrame:
    from pykrx import stock  # KRX 로그인 필요

    codes = stock.get_index_portfolio_deposit_file(KOSPI200_INDEX, on)
    if not codes:
        raise RuntimeError("pykrx가 코스피 200 구성 종목을 돌려주지 않았어요.")
    names = [stock.get_market_ticker_name(c) for c in codes]
    return pd.DataFrame({"code": codes, "name": names, "marcap": None})


def _from_fdr() -> pd.DataFrame:
    import FinanceDataReader as fdr

    return filter_listing(fdr.StockListing("KOSPI"))


def save_cache(df: pd.DataFrame, source: str) -> None:
    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    payload = {"date": date.today().isoformat(), "source": source,
               "items": df[["code", "name"]].to_dict("records")}
    UNIVERSE_CACHE.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    names = load_names()
    names.update(dict(zip(df["code"], df["name"])))
    NAMES_PATH.write_text(json.dumps(names, ensure_ascii=False, indent=1), encoding="utf-8")


def load_cache() -> tuple[pd.DataFrame, str] | None:
    if not UNIVERSE_CACHE.exists():
        return None
    p = json.loads(UNIVERSE_CACHE.read_text(encoding="utf-8"))
    return pd.DataFrame(p["items"]), f"cache({p['source']}, {p['date']})"


def load_names() -> dict:
    if NAMES_PATH.exists():
        return json.loads(NAMES_PATH.read_text(encoding="utf-8"))
    return {}


def get_universe(refresh: bool = True) -> tuple[pd.DataFrame, str]:
    """(종목표[code,name], 출처) 를 돌려줘요."""
    if refresh:
        attempts = []
        if config.USE_FLOW:
            attempts.append(("pykrx 공식 코스피 200", _from_pykrx))
        attempts.append(("FDR 코스피 시총 상위 200", _from_fdr))
        for label, fn in attempts:
            try:
                df = fn()
                if len(df) >= 50:
                    save_cache(df, label)
                    return df, label
            except Exception as e:  # 네트워크·로그인 실패는 다음 소스로
                print(f"[universe] {label} 실패: {e}")
    cached = load_cache()
    if cached is None:
        raise RuntimeError("종목 목록을 가져오지 못했고 저장된 목록도 없어요.")
    return cached


def pit_constituents(dates: list[str]) -> dict[str, set[str]]:
    """백테스트용 시점별 코스피 200 구성 종목 (KRX 계정 필요).

    dates: 'YYYYMMDD' 목록 (보통 매년 6월·12월). 실패한 날짜는 건너뛰어요.
    """
    from pykrx import stock

    out = {}
    for d in dates:
        try:
            codes = stock.get_index_portfolio_deposit_file(KOSPI200_INDEX, d)
            if codes:
                out[d] = set(codes)
        except Exception as e:
            print(f"[universe] {d} 구성 종목 실패: {e}")
    return out
