import json

import pandas as pd

import bot
import config
import dashboard
import news
import universe
from conftest import make_series


def _setup(monkeypatch, prices):
    names = {"000001": "골든A", "000002": "데드B", "000003": "보유C", "000004": "정지D"}
    uni = pd.DataFrame({"code": list(prices), "name": [names[c] for c in prices]})
    monkeypatch.setattr(universe, "get_universe", lambda refresh=True: (uni, "test"))
    monkeypatch.setattr(bot.data, "get_many", lambda codes, refresh=True: {c: prices[c] for c in codes if c in prices})
    calls = []
    monkeypatch.setattr(news, "collect", lambda cands: calls.append(cands) or {
        c["code"]: {"filings": [{"date": "20261127", "title": "유상증자결정", "url": "u", "tag": "risk",
                                 "matched": ["유상증자"]}], "news": [], "errors": [],
                    "risk_flags": ["유상증자"], "positive_flags": []} for c in cands})
    return calls


def _aligned():
    g = make_series("golden", 0)
    d = make_series("dead", 1)
    # 날짜를 같은 마지막 날로 맞춰요
    last = pd.Timestamp("2026-11-27")
    g.index = pd.bdate_range(end=last, periods=len(g))
    d.index = pd.bdate_range(end=last, periods=len(d))
    held = make_series("dead", 10, seed=3)
    held.index = pd.bdate_range(end=last, periods=len(held))
    stale = make_series("golden", 0, seed=5)
    stale.index = pd.bdate_range(end=last - pd.Timedelta(days=7), periods=len(stale))
    return {"000001": g, "000002": d, "000003": held, "000004": stale}


def test_run_end_to_end_and_dedupe(monkeypatch):
    prices = _aligned()
    calls = _setup(monkeypatch, prices)
    bot.ledger_buy("000003", 100.0, 3, name="보유C")

    sig = bot.run()
    assert sig["date"] == "2026-11-27"
    assert [x["code"] for x in sig["buys"]] == ["000001"]          # 정지D(오래된 봉)는 제외
    sell_codes = {x["code"] for x in sig["sells"]}
    assert {"000002", "000003"} <= sell_codes                      # 새 데드크로스 + 보유 종목 하락
    assert "악재 공시: 유상증자" in sig["buys"][0]["risk_flags"]
    assert "000004" in sig["stale"]
    assert {c["code"] for c in calls[0]} >= {"000001", "000002", "000003"}

    saved = json.loads(bot.LATEST.read_text(encoding="utf-8"))
    assert saved["date"] == "2026-11-27" and (bot.SNAP_DIR / "2026-11-27.json").exists()
    html = config.DASHBOARD_PATH.read_text(encoding="utf-8")
    assert "골든A" in html and "유상증자" in html

    assert bot.run() is None                                      # 같은 종가 → 알림·뉴스 재수집 없음
    assert len(calls) == 1
    assert bot.run(force=True) is not None


def test_ledger_commands():
    bot.main(["--bought", "5930", "71000", "3"])
    assert bot.load_ledger()["005930"]["qty"] == 3
    bot.main(["--half", "005930"])
    assert bot.load_ledger()["005930"]["half_sold"]
    bot.main(["--sold", "005930"])
    assert bot.load_ledger() == {}


def test_dashboard_with_team_md_and_escaping(monkeypatch):
    prices = _aligned()
    _setup(monkeypatch, prices)
    bot.run()
    config.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    dashboard.TEAM_MD.write_text("# AI 추천팀 회의록 (2026-11-27 종가 기준)\n\n## PM 결론\n| 순위 | 종목 |\n|---|---|\n"
                                 "| 1 | **골든A** <script>x</script> |\n- [근거](https://example.com)\n", encoding="utf-8")
    dashboard.render()
    html = config.DASHBOARD_PATH.read_text(encoding="utf-8")
    assert "<b>골든A</b>" in html and "&lt;script&gt;" in html and "<script>x" not in html
    assert 'href="https://example.com"' in html
    assert "회의록 날짜가 최신 종가와 달라요" not in html


def test_dashboard_empty_state():
    dashboard.render()
    assert "아직 실행 기록이 없어요" in config.DASHBOARD_PATH.read_text(encoding="utf-8")


def test_md_table_keeps_dash_rank_rows():
    html = dashboard.md_to_html("| 순위 | 종목 |\n|---|:---:|\n| 1 | A |\n| - | B |\n")
    assert "<td>B</td>" in html and html.count("<tr>") == 3


def test_snapshot_numbers_stay_numeric(monkeypatch):
    _setup(monkeypatch, _aligned())
    bot.run()
    saved = json.loads(bot.LATEST.read_text(encoding="utf-8"))
    for it in saved["buys"] + saved["sells"] + saved["table"]:
        assert isinstance(it["cross_days_ago"], (int, type(None)))
        assert isinstance(it["close"], float) and isinstance(it["score"], int)
