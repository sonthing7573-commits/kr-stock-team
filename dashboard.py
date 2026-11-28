"""dashboard_kr.html 생성 (HTML 한 장, 외부 파일·네트워크 불필요)."""
from __future__ import annotations

import html
import json
import re

import config

LATEST = config.STATE_DIR / "kr_latest.json"
LEDGER = config.STATE_DIR / "ledger.json"
TEAM_MD = config.REPORTS_DIR / "kr_team_latest.md"
BT_SUMMARY = config.REPORTS_DIR / "kr_backtest_summary.json"

e = lambda s: html.escape(str(s if s is not None else ""))


def _read(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _inline(s: str) -> str:
    s = e(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2" target="_blank" rel="noopener">\1</a>', s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    return s


def md_to_html(md: str) -> str:
    """회의록용 간단 마크다운 변환 (제목, 목록, 표, 굵게, 링크)."""
    out, in_ul, table = [], False, []

    def flush_table():
        nonlocal table
        if not table:
            return
        rows = [r for r in table if not re.fullmatch(r"\s*\|?[\s:\-|]+\|?\s*", r)]
        cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
        h = "".join(f"<th>{_inline(c)}</th>" for c in cells[0])
        b = "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>" for r in cells[1:])
        out.append(f"<table><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table>")
        table = []

    for line in md.splitlines():
        if line.strip().startswith("|"):
            table.append(line)
            continue
        flush_table()
        m = re.match(r"^(#{1,4})\s+(.*)", line)
        is_li = re.match(r"^\s*[-*]\s+(.*)", line)
        if in_ul and not is_li:
            out.append("</ul>")
            in_ul = False
        if m:
            lvl = min(len(m.group(1)) + 1, 5)
            out.append(f"<h{lvl}>{_inline(m.group(2))}</h{lvl}>")
        elif is_li:
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{_inline(is_li.group(1))}</li>")
        elif line.strip():
            out.append(f"<p>{_inline(line)}</p>")
    flush_table()
    if in_ul:
        out.append("</ul>")
    return "\n".join(out)


def _won(x):
    return f"{x:,.0f}" if isinstance(x, (int, float)) else "-"


def _flow_cell(fl):
    if not fl:
        return '<span class="muted">-</span>'
    r = fl.get(f"net_{config.FLOW_DAYS[-1]}d_ratio")
    cls = "up" if r and r > 0 else "down"
    return f'<span class="{cls}">{r:+.2f}</span> <span class="muted">({fl["flow_score"]})</span>'


def _news_block(code, nws):
    n = (nws or {}).get(code)
    if not n:
        return ""
    parts = []
    for f in n.get("filings", [])[:8]:
        cls = {"risk": "tag-risk", "positive": "tag-pos"}.get(f["tag"], "tag")
        parts.append(f'<li><span class="{cls}">공시</span> {e(f["date"])} '
                     f'<a href="{e(f["url"])}" target="_blank" rel="noopener">{e(f["title"])}</a></li>')
    for a in n.get("news", [])[:6]:
        parts.append(f'<li><span class="tag">뉴스</span> {e(a["date"])} '
                     f'<a href="{e(a["url"])}" target="_blank" rel="noopener">{e(a["title"])}</a> '
                     f'<span class="muted">{e(a["source"])}</span></li>')
    for err in n.get("errors", []):
        parts.append(f'<li class="muted">{e(err)}</li>')
    if not parts:
        parts.append('<li class="muted">최근 7일 공시·뉴스 없음</li>')
    return f'<details><summary>공시·뉴스 {len(n.get("filings", []))}·{len(n.get("news", []))}</summary><ul class="news">{"".join(parts)}</ul></details>'


def _signal_table(items, nws, kind):
    if not items:
        return '<p class="muted">오늘은 해당 종목이 없어요.</p>'
    rows = []
    for x in items:
        flags = " ".join(f'<span class="tag-risk">{e(f)}</span>' for f in x.get("risk_flags", []))
        held = '<span class="tag-pos">보유</span> ' if x.get("held") else ""
        extra = ""
        if kind == "tp":
            extra = f'<td>{_won(x["entry_price"])}</td><td class="up">{x["gain"]:+.1%}</td>'
        rows.append(
            f'<tr><td>{held}<b>{e(x["name"])}</b><br><span class="muted">{e(x["code"])}</span></td>'
            f'<td>{_won(x["close"])}</td><td>{"오늘" if x["cross_days_ago"] == 0 else str(x["cross_days_ago"]) + "일 전"}</td><td>{e(x["rsi"])}</td>'
            f'<td>{e(x["score"])}</td><td>{_flow_cell(x.get("flow"))}</td>{extra}'
            f'<td>{flags or "-"}{_news_block(x["code"], nws)}</td></tr>')
    head_extra = "<th>매수가</th><th>수익률</th>" if kind == "tp" else ""
    return ('<table><thead><tr><th>종목</th><th>종가</th><th>크로스</th><th>RSI</th><th>기술점수</th>'
            f'<th>수급(20일)</th>{head_extra}<th>리스크 · 근거</th></tr></thead><tbody>{"".join(rows)}</tbody></table>')


def _all_table(rows):
    rows = [r for r in rows if r.get("cross_days_ago") is not None][:60]
    body = "".join(
        f'<tr><td>{e(r["name"])} <span class="muted">{e(r["code"])}</span></td>'
        f'<td class="{"up" if r["state"] == "up" else "down"}">{"상승" if r["state"] == "up" else "하락"}</td>'
        f'<td>{"골든" if r["cross_kind"] == "golden" else "데드"} {e(r["cross_days_ago"])}일 전</td>'
        f'<td>{_won(r["close"])}</td><td>{e(r["rsi"])}</td><td>{e(r["score"])}</td></tr>' for r in rows)
    return ('<table><thead><tr><th>종목</th><th>추세</th><th>마지막 크로스</th><th>종가</th><th>RSI</th>'
            f'<th>점수</th></tr></thead><tbody>{body}</tbody></table>')


def _backtest_html(bt):
    if not bt:
        return '<p class="muted">아직 백테스트를 돌리지 않았어요. <code>python backtest.py</code></p>'
    rows = "".join(f'<tr><td>{e(r["label"])}</td><td>{r["cagr"]:.1%}</td><td>{r["mdd"]:.1%}</td>'
                   f'<td>{e(r.get("trades", "-"))}</td><td>{e(r.get("win_rate", "-"))}</td></tr>' for r in bt["results"])
    return (f'<p class="muted">{e(bt["period"])} · {e(bt["note"])}</p>'
            '<table><thead><tr><th>방식</th><th>연수익률</th><th>최대 낙폭</th><th>거래 수</th><th>승률</th></tr></thead>'
            f'<tbody>{rows}</tbody></table>')


CSS = """
:root{--bg:#f7f7f5;--card:#fff;--ink:#1d1d1f;--muted:#8a8a8e;--line:#e6e6e3;--up:#d1352b;--down:#1f5fbf;--accent:#3d5a80}
@media (prefers-color-scheme:dark){:root{--bg:#161617;--card:#1f1f21;--ink:#ececec;--muted:#8d8d92;--line:#333;--up:#ff6b5e;--down:#6aa5ff;--accent:#8fb3e0}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.6 -apple-system,"Apple SD Gothic Neo","Pretendard",sans-serif}
main{max-width:1100px;margin:0 auto;padding:28px 20px 60px}h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:0 0 12px}
section{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px 20px;margin:16px 0}
table{width:100%;border-collapse:collapse;font-size:13px}th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:500}.muted{color:var(--muted)}.up{color:var(--up)}.down{color:var(--down)}
.tag,.tag-risk,.tag-pos{display:inline-block;font-size:11px;padding:0 6px;border-radius:4px;margin:1px 2px 1px 0;border:1px solid var(--line)}
.tag-risk{color:var(--up);border-color:var(--up)}.tag-pos{color:var(--down);border-color:var(--down)}
ul.news{margin:6px 0 0;padding-left:16px}details summary{cursor:pointer;color:var(--accent);font-size:12px;margin-top:4px}
.kpis{display:flex;gap:12px;flex-wrap:wrap;margin-top:10px}.kpi{border:1px solid var(--line);border-radius:10px;padding:8px 14px;min-width:120px}
.kpi b{font-size:20px;display:block}.team h2,.team h3,.team h4{margin:14px 0 6px}code{font-size:12px;background:var(--bg);padding:0 4px;border-radius:4px}
"""


def render(path=None) -> str:
    path = path or config.DASHBOARD_PATH
    sig = _read(LATEST)
    ledger = _read(LEDGER, {})
    bt = _read(BT_SUMMARY)
    team = TEAM_MD.read_text(encoding="utf-8") if TEAM_MD.exists() else ""

    if not sig:
        body = '<section><p>아직 실행 기록이 없어요. <code>python bot.py</code>를 먼저 실행하세요.</p></section>'
    else:
        meta = sig.get("meta", {})
        nws = sig.get("news", {})
        team_date_ok = sig["date"] in team[:300] if team else False
        team_note = "" if team_date_ok or not team else '<p class="muted">※ 회의록 날짜가 최신 종가와 달라요. 오늘 회의 전이거나 지난 회의록이에요.</p>'
        held_rows = "".join(f'<tr><td>{e(v["name"])} <span class="muted">{e(k)}</span></td><td>{_won(v["entry_price"])}</td>'
                            f'<td>{e(v["qty"])}주</td><td>{e(v["date"])}</td><td>{"절반 익절" if v.get("half_sold") else ""}</td></tr>'
                            for k, v in ledger.items())
        body = f"""
<section><h1>🇰🇷 코스피 추천팀 대시보드</h1>
<div class="muted">종가 기준일 {e(sig["date"])} · 실행 {e(meta.get("run_at"))} · 종목 {e(meta.get("universe_size"))}개 ({e(meta.get("universe_source"))})
 · 수급 {"켜짐" if meta.get("use_flow") else "꺼짐(KRX 계정 없음)"} · DART {"켜짐" if meta.get("dart") else "꺼짐(키 없음)"}</div>
<div class="kpis"><div class="kpi"><span class="muted">매수 추천</span><b class="up">{len(sig["buys"])}</b></div>
<div class="kpi"><span class="muted">매도 신호</span><b class="down">{len(sig["sells"])}</b></div>
<div class="kpi"><span class="muted">익절 참고</span><b>{len(sig["take_profit"])}</b></div>
<div class="kpi"><span class="muted">보유 기록</span><b>{len(ledger)}</b></div></div></section>
<section class="team">{"" if team.lstrip().startswith("#") else "<h2>AI 추천팀 회의록</h2>"}{team_note}{md_to_html(team) if team else '<p class="muted">아직 회의록이 없어요. 평일 16:40 예약 작업이 reports/kr_team_latest.md를 써요.</p>'}</section>
<section><h2>매수 추천 (골든크로스 {config.FRESH_CROSS_DAYS}거래일 이내)</h2>{_signal_table(sig["buys"], nws, "buy")}</section>
<section><h2>매도 신호 (데드크로스 · 보유 종목 하락 추세)</h2>{_signal_table(sig["sells"], nws, "sell")}</section>
<section><h2>익절 참고 (+{config.TAKE_PROFIT_PCT:.0%} 이상 & RSI {config.TAKE_PROFIT_RSI} 이상 → 절반)</h2>{_signal_table(sig["take_profit"], nws, "tp")}</section>
<section><h2>보유 기록</h2>{('<table><thead><tr><th>종목</th><th>매수가</th><th>수량</th><th>날짜</th><th></th></tr></thead><tbody>' + held_rows + '</tbody></table>') if ledger else '<p class="muted">없음. 산 뒤 <code>python bot.py --bought 코드 가격 수량</code></p>'}</section>
<section><h2>최근 크로스 신호표</h2>{_all_table(sig["table"])}</section>
<section><h2>백테스트</h2>{_backtest_html(bt)}</section>"""

    body += f"""
<section><h2>기준</h2><ul>
<li>매수 추천: 완성된 일봉 종가 기준 {config.SHORT_MA}일선이 {config.LONG_MA}일선을 상향 돌파. {config.FRESH_CROSS_DAYS}거래일 동안 유지.</li>
<li>매도 신호: 데드크로스, 또는 보유 기록 종목이 하락 추세.</li>
<li>기술점수(0~100)와 수급은 후보 순서를 정하는 참고값이에요. 신호 자체는 바꾸지 않아요.</li>
<li>뉴스·공시는 추천팀이 가감점과 보류 판단에만 써요. 백테스트로 검증되지 않았어요.</li>
<li>주문 기능은 없어요. 살지 말지, 얼마를 살지는 직접 정해요. 수익은 보장되지 않아요.</li></ul></section>"""

    doc = f'<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>코스피 추천팀</title><style>{CSS}</style></head><body><main>{body}</main></body></html>'
    path.write_text(doc, encoding="utf-8")
    return str(path)


if __name__ == "__main__":
    print(render())
