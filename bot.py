"""한국 코스피 추천 봇 (주문 기능 없음).

평일 16:10(launchd)에 실행:
  종가 수집 → 크로스·RSI·참고 점수 → 후보만 수급·공시·뉴스 수집
  → 스냅샷(state/kr_latest.json) → 맥 알림 → 대시보드(dashboard_kr.html)

사용법:
  python bot.py                       일반 실행 (같은 종가면 알림 생략, 대시보드만 갱신)
  python bot.py --force               같은 종가여도 다시 계산·알림
  python bot.py --dashboard-only      대시보드만 다시 만들기 (회의록 반영용)
  python bot.py --bought 005930 71000 3   추천으로 산 종목 기록 (가격, 수량)
  python bot.py --sold 005930             판 종목 기록 삭제
  python bot.py --half 005930             절반 익절했다고 표시
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import traceback
from datetime import datetime

import config
import dashboard
import data
import news
import strategy
import universe

LAST_RUN = config.STATE_DIR / "last_run.json"
LEDGER = config.STATE_DIR / "ledger.json"
LATEST = config.STATE_DIR / "kr_latest.json"
SNAP_DIR = config.STATE_DIR / "snapshots"


# ── 상태 파일 ─────────────────────────────────────────────
def _read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _json_default(o):
    """numpy 숫자를 진짜 숫자로 저장 (문자열이 되지 않게)."""
    import numpy as np
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return str(o)


def _write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=_json_default), encoding="utf-8")
    tmp.replace(path)


def load_ledger() -> dict:
    return _read(LEDGER, {})


def ledger_buy(code: str, price: float, qty: int, name: str = "") -> None:
    led = load_ledger()
    led[code] = {"name": name or universe.load_names().get(code, code), "entry_price": float(price),
                 "qty": int(qty), "date": datetime.now().strftime("%Y-%m-%d"), "half_sold": False}
    _write(LEDGER, led)


def ledger_sell(code: str) -> None:
    led = load_ledger()
    led.pop(code, None)
    _write(LEDGER, led)


def ledger_half(code: str) -> None:
    led = load_ledger()
    if code in led:
        led[code]["half_sold"] = True
        _write(LEDGER, led)


# ── 알림 ──────────────────────────────────────────────────
def notify(title: str, message: str) -> None:
    if not config.NOTIFY or sys.platform != "darwin":
        print(f"[알림] {title}: {message}")
        return
    esc = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')
    script = f'display notification "{esc(message)}" with title "{esc(title)}"'
    subprocess.run(["osascript", "-e", script], check=False)


# ── 신호 계산 ─────────────────────────────────────────────
def compute_signals(prices: dict, names: dict, ledger: dict) -> dict:
    """prices: {code: OHLCV df} → 추천·매도·익절·전체 신호표."""
    valid = {c: df for c, df in prices.items() if len(df) >= config.LONG_MA + 2}
    if not valid:
        raise RuntimeError("200일 이상 데이터가 있는 종목이 없어요.")
    latest = max(df.index[-1] for df in valid.values()).strftime("%Y-%m-%d")

    rows, buys, sells, tps, stale = [], [], [], [], []
    for code, df in valid.items():
        f = strategy.tech_features(df)
        f.update(code=code, name=names.get(code, code), score=strategy.tech_score(f))
        if f["date"] != latest:  # 거래정지 등으로 오늘 봉이 없음
            stale.append(code)
            f["stale"] = True
        rows.append(f)
        fresh = f["cross_days_ago"] is not None and f["cross_days_ago"] < config.FRESH_CROSS_DAYS
        if f.get("stale"):
            continue
        if fresh and f["cross_kind"] == "golden" and f["state"] == "up":
            buys.append(f)
        held = code in ledger
        if (fresh and f["cross_kind"] == "dead") or (held and f["state"] == "down"):
            sells.append({**f, "held": held})
        if held and not ledger[code].get("half_sold"):
            if strategy.take_profit_hint(ledger[code]["entry_price"], f):
                tps.append({**f, "entry_price": ledger[code]["entry_price"],
                            "gain": round(f["close"] / ledger[code]["entry_price"] - 1, 4)})
    buys.sort(key=lambda x: (-x["score"], x["cross_days_ago"]))
    sells.sort(key=lambda x: (not x["held"], x["cross_days_ago"] or 0))
    rows.sort(key=lambda x: (x["cross_days_ago"] if x["cross_days_ago"] is not None else 9999))
    return {"date": latest, "buys": buys, "sells": sells, "take_profit": tps,
            "table": rows, "stale": stale}


def risk_review(item: dict, nw: dict | None) -> list[str]:
    """규칙 기반 1차 리스크 체크 (추천팀 리스크 매니저가 참고)."""
    flags = []
    if item.get("rsi") is not None and item["rsi"] > config.OVERHEAT_RSI:
        flags.append(f"과열 RSI {item['rsi']}")
    if nw and nw.get("risk_flags"):
        flags.append("악재 공시: " + ", ".join(nw["risk_flags"]))
    fl = item.get("flow")
    if fl and fl.get(f"net_{config.FLOW_DAYS[-1]}d_ratio", 0) < -0.5:
        flags.append("외국인·기관 20일 순매도 강함")
    return flags


def enrich(sig: dict, ledger: dict, with_news: bool = True) -> dict:
    cands = {}
    for group in ("buys", "sells", "take_profit"):
        for it in sig[group]:
            cands[it["code"]] = it["name"]
    for code, pos in ledger.items():
        cands.setdefault(code, pos.get("name", code))

    flows = {}
    if config.USE_FLOW:
        for it in sig["buys"] + sig["sells"]:
            flows[it["code"]] = strategy.flow_features(data.get_flow(it["code"]), it["avg_value_20d"])
    nws = news.collect([{"code": c, "name": n} for c, n in cands.items()]) if (with_news and cands) else {}

    for group in ("buys", "sells", "take_profit"):
        for it in sig[group]:
            it["flow"] = flows.get(it["code"])
            it["risk_flags"] = risk_review(it, nws.get(it["code"]))
    sig["news"] = nws
    return sig


# ── 실행 ──────────────────────────────────────────────────
def run(force: bool = False, refresh: bool = True, notify_on: bool = True, with_news: bool = True) -> dict | None:
    started = datetime.now()
    uni, source = universe.get_universe(refresh=refresh)
    names = universe.load_names() | dict(zip(uni["code"], uni["name"]))
    ledger = load_ledger()
    codes = sorted(set(uni["code"]) | set(ledger))
    print(f"[bot] 종목 {len(codes)}개 ({source})")

    prices = data.get_many(codes, refresh=refresh)
    sig = compute_signals(prices, names, ledger)

    last = _read(LAST_RUN, {})
    if last.get("date") == sig["date"] and not force:
        print(f"[bot] {sig['date']} 종가는 이미 처리했어요. 대시보드만 갱신해요.")
        dashboard.render()
        return None

    sig = enrich(sig, ledger, with_news=with_news)
    sig["meta"] = {"universe_source": source, "universe_size": len(uni), "run_at": started.isoformat(timespec="seconds"),
                   "use_flow": config.USE_FLOW, "dart": bool(config.DART_API_KEY),
                   "ledger": ledger, "elapsed_sec": round((datetime.now() - started).total_seconds(), 1)}
    _write(LATEST, sig)
    _write(SNAP_DIR / f"{sig['date']}.json", sig)

    b = ", ".join(f"{x['name']}" for x in sig["buys"][:5]) or "없음"
    s = ", ".join(f"{x['name']}" for x in sig["sells"][:5]) or "없음"
    if notify_on:
        notify(f"🇰🇷 코스피 신호 {sig['date']}", f"매수 추천: {b} / 매도 신호: {s}")
        if sig["take_profit"]:
            notify("익절 참고", ", ".join(x["name"] for x in sig["take_profit"]))
    _write(LAST_RUN, {"date": sig["date"], "at": datetime.now().isoformat(timespec="seconds"),
                      "buys": len(sig["buys"]), "sells": len(sig["sells"])})
    dashboard.render()
    print(f"[bot] 완료: 매수 {len(sig['buys'])}, 매도 {len(sig['sells'])}, 익절 {len(sig['take_profit'])}")
    return sig


def main(argv=None):
    ap = argparse.ArgumentParser(description="코스피 골든크로스 추천 봇 (주문 없음)")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--no-refresh", action="store_true", help="네트워크 없이 캐시만 사용")
    ap.add_argument("--no-notify", action="store_true")
    ap.add_argument("--no-news", action="store_true")
    ap.add_argument("--dashboard-only", action="store_true")
    ap.add_argument("--bought", nargs=3, metavar=("CODE", "PRICE", "QTY"))
    ap.add_argument("--sold", metavar="CODE")
    ap.add_argument("--half", metavar="CODE")
    a = ap.parse_args(argv)

    if a.bought:
        ledger_buy(a.bought[0].zfill(6), float(a.bought[1]), int(a.bought[2]))
        print("기록했어요:", a.bought)
        return
    if a.sold:
        ledger_sell(a.sold.zfill(6))
        print("삭제했어요:", a.sold)
        return
    if a.half:
        ledger_half(a.half.zfill(6))
        print("절반 익절 표시:", a.half)
        return
    if a.dashboard_only:
        dashboard.render()
        print("대시보드:", config.DASHBOARD_PATH)
        return
    try:
        run(force=a.force, refresh=not a.no_refresh, notify_on=not a.no_notify, with_news=not a.no_news)
    except Exception:
        config.LOGS_DIR.mkdir(parents=True, exist_ok=True)
        (config.LOGS_DIR / "last_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        notify("코스피 봇 오류", "logs/last_error.txt를 확인하세요")
        raise


if __name__ == "__main__":
    main()
