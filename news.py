"""뉴스·공시 수집 (전부 무료).

- DART Open API: 회사가 직접 낸 공시. 무료 인증키(DART_API_KEY)가 필요해요.
- 구글 뉴스 RSS: 키 없이 헤드라인만 받아요. 기사 본문은 저장하지 않아요.
후보 종목(새 크로스 + 보유 종목)만 조회해서 호출 수가 하루 수십 건 수준이에요.
뉴스는 매수·매도 신호를 만들지 않고, 추천팀 회의의 참고 자료로만 써요.
"""
from __future__ import annotations

import io
import json
import time
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import config

DART_BASE = "https://opendart.fss.or.kr/api"
DART_VIEW = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo="
CORP_CODES_PATH = config.STATE_DIR / "dart_corp_codes.json"
CORP_CODES_MAX_AGE_DAYS = 30
UA = {"User-Agent": "Mozilla/5.0 (kr_stock_team personal research bot)"}


def _get(url: str, params: dict | None = None, timeout: int = 20):
    import requests

    r = requests.get(url, params=params, headers=UA, timeout=timeout)
    r.raise_for_status()
    return r


# ── 공시 분류 ──────────────────────────────────────────────
def classify_title(title: str) -> tuple[str, list[str]]:
    """공시 제목 → ('risk' | 'positive' | 'neutral', 걸린 키워드)."""
    t = title.replace(" ", "")
    risk = [k for k in config.DART_RISK_KEYWORDS if k.replace(" ", "") in t]
    if risk:
        return "risk", risk
    pos = [k for k in config.DART_POSITIVE_KEYWORDS if k.replace(" ", "") in t]
    if pos:
        return "positive", pos
    return "neutral", []


# ── DART ───────────────────────────────────────────────────
def parse_corp_codes(zip_bytes: bytes) -> dict[str, str]:
    """corpCode.xml ZIP → {종목코드: 고유번호}. 상장사만."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        xml_name = next(n for n in z.namelist() if n.lower().endswith(".xml"))
        root = ET.fromstring(z.read(xml_name))
    out = {}
    for item in root.iter("list"):
        stock = (item.findtext("stock_code") or "").strip()
        corp = (item.findtext("corp_code") or "").strip()
        if stock and corp:
            out[stock] = corp
    return out


def load_corp_codes(api_key: str = None, refresh: bool = False) -> dict[str, str]:
    api_key = api_key if api_key is not None else config.DART_API_KEY
    if CORP_CODES_PATH.exists() and not refresh:
        p = json.loads(CORP_CODES_PATH.read_text(encoding="utf-8"))
        age = datetime.now() - datetime.fromisoformat(p["saved"])
        if age.days < CORP_CODES_MAX_AGE_DAYS or not api_key:
            return p["codes"]
    if not api_key:
        return {}
    r = _get(f"{DART_BASE}/corpCode.xml", {"crtfc_key": api_key}, timeout=60)
    if not r.content.startswith(b"PK"):  # 오류면 JSON/XML 메시지가 와요
        raise RuntimeError(f"DART corpCode 오류: {r.text[:200]}")
    codes = parse_corp_codes(r.content)
    config.STATE_DIR.mkdir(parents=True, exist_ok=True)
    CORP_CODES_PATH.write_text(json.dumps({"saved": datetime.now().isoformat(), "codes": codes}),
                               encoding="utf-8")
    return codes


def dart_filings(stock_code: str, corp_codes: dict[str, str], end: datetime | None = None,
                 days: int = config.NEWS_LOOKBACK_DAYS, api_key: str = None) -> list[dict]:
    api_key = api_key if api_key is not None else config.DART_API_KEY
    corp = corp_codes.get(stock_code)
    if not api_key or not corp:
        return []
    end = end or datetime.now()
    params = {"crtfc_key": api_key, "corp_code": corp,
              "bgn_de": (end - timedelta(days=days)).strftime("%Y%m%d"),
              "end_de": end.strftime("%Y%m%d"), "page_count": 100}
    j = _get(f"{DART_BASE}/list.json", params).json()
    if j.get("status") not in ("000", "013"):  # 013 = 조회된 데이터 없음
        raise RuntimeError(f"DART list 오류 {j.get('status')}: {j.get('message')}")
    return [to_filing(x) for x in j.get("list", [])]


def to_filing(x: dict) -> dict:
    title = x.get("report_nm", "").strip()
    tag, matched = classify_title(title)
    return {"date": x.get("rcept_dt", ""), "title": title, "filer": x.get("flr_nm", ""),
            "url": DART_VIEW + x.get("rcept_no", ""), "tag": tag, "matched": matched}


# ── 구글 뉴스 RSS ─────────────────────────────────────────
def google_news_url(query: str) -> str:
    return f"https://news.google.com/rss/search?q={quote(query)}&hl=ko&gl=KR&ceid=KR:ko"


def parse_rss(xml_text: str, now: datetime | None = None, days: int = config.NEWS_LOOKBACK_DAYS,
              max_items: int = config.NEWS_MAX_ITEMS) -> list[dict]:
    root = ET.fromstring(xml_text)
    now = now or datetime.now().astimezone()
    out, seen = [], set()
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        src = (item.findtext("source") or "").strip()
        if src and title.endswith(" - " + src):
            title = title[: -len(src) - 3]
        try:
            pub = parsedate_to_datetime(item.findtext("pubDate") or "")
        except (TypeError, ValueError):
            continue
        if pub.tzinfo is None:
            pub = pub.astimezone()
        if (now - pub).days > days or title in seen:
            continue
        seen.add(title)
        out.append({"date": pub.strftime("%Y-%m-%d"), "title": title, "source": src,
                    "url": (item.findtext("link") or "").strip()})
    out.sort(key=lambda x: x["date"], reverse=True)
    return out[:max_items]


NEWS_QUERY_SUFFIX = "(주가 OR 주식 OR 실적 OR 공시 OR 증권)"


def news_query(name: str) -> str:
    """종목명만 검색하면 동명 기사(예: 농심신라면배 바둑)가 섞여서 증시 관련 단어를 함께 걸어요."""
    return f'"{name}" {NEWS_QUERY_SUFFIX}'


def google_news(name: str, **kw) -> list[dict]:
    r = _get(google_news_url(news_query(name)))
    items = parse_rss(r.text, **kw)
    if not items:  # 너무 좁으면 종목명만으로 한 번 더
        items = parse_rss(_get(google_news_url(f'"{name}"')).text, **kw)
    return items


# ── 묶음 수집 ─────────────────────────────────────────────
def collect(candidates: list[dict], pause: float = 0.3) -> dict[str, dict]:
    """candidates: [{code, name}] → {code: {filings, news, risk_flags, positive_flags, errors}}"""
    out = {}
    corp_codes = {}
    errors_global = []
    if config.DART_API_KEY:
        try:
            corp_codes = load_corp_codes()
        except Exception as e:
            errors_global.append(f"DART 고유번호 실패: {e}")
    for c in candidates:
        code, name = c["code"], c["name"]
        rec = {"filings": [], "news": [], "errors": list(errors_global)}
        try:
            rec["filings"] = dart_filings(code, corp_codes)
        except Exception as e:
            rec["errors"].append(f"DART: {e}")
        try:
            rec["news"] = google_news(name)
        except Exception as e:
            rec["errors"].append(f"뉴스: {e}")
        rec["risk_flags"] = sorted({m for f in rec["filings"] if f["tag"] == "risk" for m in f["matched"]})
        rec["positive_flags"] = sorted({m for f in rec["filings"] if f["tag"] == "positive" for m in f["matched"]})
        if not config.DART_API_KEY:
            rec["errors"].append("DART_API_KEY가 없어 공시를 건너뛰었어요.")
        out[code] = rec
        time.sleep(pause)
    return out
