"""한국 코스피 추천팀 봇 설정.

모든 데이터 소스는 무료예요.
- 주가: FinanceDataReader (네이버 차트, 로그인 불필요)
- 종목 목록: FinanceDataReader 코스피 시가총액 상위 N (로그인 불필요)
- 공시: DART Open API (무료 인증키)
- 뉴스: 구글 뉴스 RSS (키 불필요) + 추천팀 회의 때 Claude 웹 검색
- 선택: pykrx (무료 KRX 회원 계정) → 공식 코스피 200 구성 종목, 외국인·기관 수급
"""
from pathlib import Path
import os

BASE_DIR = Path(__file__).resolve().parent
STATE_DIR = BASE_DIR / "state"
REPORTS_DIR = BASE_DIR / "reports"
LOGS_DIR = BASE_DIR / "logs"
CACHE_DIR = BASE_DIR / "data_cache"
DASHBOARD_PATH = BASE_DIR / "dashboard_kr.html"
ENV_PATH = BASE_DIR / ".env"


def load_env(path: Path = ENV_PATH) -> None:
    """.env 파일을 환경 변수로 읽어요. 이미 설정된 값은 덮어쓰지 않아요."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()

# ── 종목 범위 ──────────────────────────────────────────────
# "kospi200": KRX 계정이 있으면 공식 코스피 200, 없으면 코스피 시총 상위 200으로 대체
UNIVERSE = "kospi200"
UNIVERSE_SIZE = 200
EXCLUDE_PREFERRED = True      # 우선주 제외 (종목코드 끝자리가 0이 아닌 것)
EXCLUDE_NAME_KEYWORDS = ("스팩", "리츠", "인프라")

# ── 신호 규칙 (미국 봇과 동일) ─────────────────────────────
SHORT_MA = 50
LONG_MA = 200
FRESH_CROSS_DAYS = 3          # 크로스 후 3거래일 동안 추천/신호에 남음
RSI_PERIOD = 14
TAKE_PROFIT_PCT = 0.30        # +30% 이상
TAKE_PROFIT_RSI = 70          # 그리고 RSI 70 이상이면 절반 익절 고려
OVERHEAT_RSI = 80             # 리스크팀 과열 경고 기준
HISTORY_START = "2004-01-01"  # 200일선 계산용 여유 포함

# ── 수급 (KRX 계정 있을 때만) ──────────────────────────────
USE_FLOW = bool(os.getenv("KRX_ID") and os.getenv("KRX_PW"))
FLOW_DAYS = (5, 20)

# ── 뉴스·공시 ──────────────────────────────────────────────
NEWS_LOOKBACK_DAYS = 7
NEWS_MAX_ITEMS = 8
DART_API_KEY = os.getenv("DART_API_KEY", "")

# 공시 제목에 들어 있으면 리스크(악재) 후보
DART_RISK_KEYWORDS = (
    "유상증자", "전환사채", "신주인수권부사채", "교환사채", "감자", "불성실공시",
    "관리종목", "상장폐지", "상장적격성", "거래정지", "매매거래정지", "횡령", "배임",
    "소송", "감사의견", "의견거절", "회생", "파산", "영업정지", "부도",
    "최대주주변경", "투자주의", "투자경고", "투자위험",
)
# 공시 제목에 들어 있으면 호재 후보
DART_POSITIVE_KEYWORDS = (
    "자기주식취득", "자기주식 취득", "자기주식소각", "주식소각", "무상증자",
    "현금ㆍ현물배당", "현금배당", "단일판매ㆍ공급계약", "단일판매·공급계약",
    "공급계약체결", "특허", "기술이전",
)

# ── 실행 시각 ─────────────────────────────────────────────
MARKET_CLOSE_HHMM = (15, 30)
SAFE_AFTER_CLOSE_HHMM = (15, 50)   # 이 시각 전이면 오늘 봉은 미완성으로 보고 버림
TIMEZONE = "Asia/Seoul"

# ── 백테스트 ───────────────────────────────────────────────
BT_START = "2005-01-01"
BT_INITIAL_CAPITAL = 10_000_000          # 원
BT_COMMISSION = 0.00015                  # 증권사 수수료 0.015% (매수·매도 각각)
BT_SLIPPAGE = 0.0005                     # 슬리피지 0.05% (매수·매도 각각)
BT_SELL_TAX = 0.0020                     # 코스피 거래세 0.05% + 농특세 0.15% (2026년 기준)
BENCHMARK = "069500"                     # KODEX 200

# ── 안전장치 ───────────────────────────────────────────────
SIGNAL_ONLY = True   # 추천 모드. 주문 기능은 아예 없어요.
NOTIFY = True        # macOS 알림
