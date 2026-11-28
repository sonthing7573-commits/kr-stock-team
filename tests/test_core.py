from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import config
import data
import news
import strategy
import universe
from conftest import make_series

KST = ZoneInfo("Asia/Seoul")


# ── strategy ──────────────────────────────────────────────
def test_golden_cross_detected_on_last_bar():
    df = make_series("golden", 0)
    state, ago, kind = strategy.last_cross(df["Close"])
    assert (state, ago, kind) == ("up", 0, "golden")


def test_dead_cross_days_ago():
    df = make_series("dead", 2)
    assert strategy.last_cross(df["Close"]) == ("down", 2, "dead")


def test_rsi_bounds_and_wilder():
    s = pd.Series(np.r_[np.linspace(100, 120, 30), np.linspace(120, 110, 10)])
    r = strategy.rsi(s)
    assert r.dropna().between(0, 100).all()
    assert strategy.rsi(pd.Series(np.arange(1, 40, dtype=float))).iloc[-1] == 100  # 오르기만 하면 100


def test_tech_score_range_and_fresh_bonus():
    f = strategy.tech_features(make_series("golden", 0))
    s0 = strategy.tech_score(f)
    s5 = strategy.tech_score({**f, "cross_days_ago": 5})
    assert 0 <= s5 < s0 <= 100


def test_take_profit_hint():
    f = {"close": 130.0, "rsi": 72}
    assert strategy.take_profit_hint(100, f)
    assert not strategy.take_profit_hint(100, {"close": 129.0, "rsi": 72})
    assert not strategy.take_profit_hint(100, {"close": 140.0, "rsi": 65})


def test_flow_features():
    flow = pd.DataFrame({"foreign": [1e9] * 20, "inst": [5e8] * 20, "retail": [-1.5e9] * 20})
    out = strategy.flow_features(flow, avg_value_20d=1e10)
    assert out["net_20d_ratio"] == 3.0 and out["flow_score"] == 100
    assert strategy.flow_features(None, 1e10) is None


# ── data ──────────────────────────────────────────────────
def test_drop_incomplete_bar_during_session():
    idx = pd.to_datetime(["2026-11-26", "2026-11-27"])
    df = pd.DataFrame({"Close": [1, 2]}, index=idx)
    during = datetime(2026, 11, 27, 11, 0, tzinfo=KST)
    after = datetime(2026, 11, 27, 16, 10, tzinfo=KST)
    assert len(data.drop_incomplete_bar(df, during)) == 1
    assert len(data.drop_incomplete_bar(df, after)) == 2


def test_get_ohlcv_falls_back_to_cache(monkeypatch):
    df = make_series("golden", 0)
    config.CACHE_DIR.mkdir(parents=True)
    df.to_csv(config.CACHE_DIR / "005930.csv")
    monkeypatch.setattr(data, "_fetch_fdr", lambda *a, **k: (_ for _ in ()).throw(OSError("blocked")))
    got = data.get_ohlcv("005930", now=datetime(2030, 1, 1, tzinfo=KST))
    assert len(got) == len(df)


# ── universe ──────────────────────────────────────────────
def test_filter_listing_excludes_preferred_spac_and_sorts():
    df = pd.DataFrame({"Code": ["005930", "005935", "123450", "000660", "999990"],
                       "Name": ["삼성전자", "삼성전자우", "하나스팩1호", "SK하이닉스", "작은회사"],
                       "Marcap": [500, 50, 10, 300, 1]})
    out = universe.filter_listing(df, size=2)
    assert list(out["code"]) == ["005930", "000660"]


def test_universe_cache_fallback(monkeypatch):
    universe.save_cache(pd.DataFrame({"code": ["005930"] * 60, "name": ["삼성전자"] * 60}), "test")
    monkeypatch.setattr(universe, "_from_fdr", lambda: (_ for _ in ()).throw(OSError("blocked")))
    df, src = universe.get_universe()
    assert src.startswith("cache(test") and len(df) == 60


# ── news ──────────────────────────────────────────────────
def test_classify_title():
    assert news.classify_title("주요사항보고서(유상증자결정)")[0] == "risk"
    assert news.classify_title("전환사채권발행결정")[0] == "risk"
    assert news.classify_title("주요사항보고서(자기주식취득결정)")[0] == "positive"
    assert news.classify_title("단일판매ㆍ공급계약체결")[0] == "positive"
    assert news.classify_title("분기보고서 (2026.09)")[0] == "neutral"


def test_parse_rss_filters_old_and_strips_source():
    xml = """<rss><channel>
    <item><title>삼성전자, 신제품 공개 - 한국경제</title><link>https://a</link>
      <pubDate>Thu, 26 Nov 2026 01:00:00 GMT</pubDate><source url="x">한국경제</source></item>
    <item><title>오래된 기사 - 매일경제</title><link>https://b</link>
      <pubDate>Thu, 01 Oct 2026 01:00:00 GMT</pubDate><source url="y">매일경제</source></item>
    </channel></rss>"""
    out = news.parse_rss(xml, now=datetime(2026, 11, 28, 16, 0, tzinfo=KST))
    assert len(out) == 1 and out[0]["title"] == "삼성전자, 신제품 공개" and out[0]["source"] == "한국경제"


def test_parse_corp_codes():
    import io, zipfile
    xml = ("<result><list><corp_code>00126380</corp_code><corp_name>삼성전자</corp_name>"
           "<stock_code>005930</stock_code></list><list><corp_code>00000001</corp_code>"
           "<corp_name>비상장</corp_name><stock_code> </stock_code></list></result>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("CORPCODE.xml", xml)
    assert news.parse_corp_codes(buf.getvalue()) == {"005930": "00126380"}


def test_to_filing_url_and_tag():
    f = news.to_filing({"rcept_dt": "20261127", "report_nm": "유상증자결정", "rcept_no": "2026112700001", "flr_nm": "x"})
    assert f["tag"] == "risk" and f["url"].endswith("2026112700001")


def test_collect_without_key_reports_and_continues(monkeypatch):
    monkeypatch.setattr(news, "google_news", lambda name: [{"date": "2026-11-27", "title": "t", "source": "s", "url": "u"}])
    out = news.collect([{"code": "005930", "name": "삼성전자"}], pause=0)
    assert out["005930"]["news"] and any("DART_API_KEY" in e for e in out["005930"]["errors"])


def test_news_query_adds_market_terms():
    q = news.news_query("농심")
    assert q.startswith('"농심"') and "주가" in q and "OR" in q
