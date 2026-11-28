# 코스피 추천팀 봇 (kr_stock_team)

미국 골든크로스 봇의 한국판이에요. **기술적 분석으로 후보를 뽑고, 공시와 뉴스는 추천팀 회의에서 검토해요.**
주문 기능은 없어요. 살지 말지, 얼마를 살지는 직접 정해요.

## 비용: 전부 무료
| 용도 | 소스 | 필요한 것 |
|---|---|---|
| 주가 (수정주가 일봉) | FinanceDataReader → 네이버 차트 | 없음 |
| 종목 목록 | FinanceDataReader 코스피 시총 상위 200 | 없음 |
| 공시 | DART Open API | 무료 인증키 (opendart.fss.or.kr → 인증키 신청) |
| 뉴스 헤드라인 | 구글 뉴스 RSS | 없음 |
| 뉴스 보충 검색 | 추천팀 회의 때 Claude 웹 검색 | 지금 쓰는 Claude 요금제 |
| (선택) 공식 코스피 200, 외국인·기관 수급 | pykrx → KRX 정보데이터시스템 | 무료 KRX 회원 계정 |

## 하루 흐름 (평일)
```
15:30 장 마감
16:10 맥(launchd) bot.py   종가 → 크로스·RSI·점수 → 후보만 수급·공시·뉴스 → 스냅샷 → 알림 → 대시보드
16:40 Claude 예약 작업     team_prompt.md대로 추천팀 회의 → reports/kr_team_latest.md
17:20 맥(launchd)          대시보드 다시 생성 (회의록 반영)
```
- 같은 종가로는 알림을 한 번만 보내요. 휴장일에는 새 종가가 없어서 자동으로 건너뛰어요.
- 장중에 실행되면(맥을 켰을 때 등) 오늘 봉은 미완성이라 버리고 전날 종가 기준으로만 봐요.

## 설치 (맥)
```bash
cd ~/minhyeong/kr_stock_team
pip install -r requirements.txt
cp .env.example .env        # DART_API_KEY 입력 (KRX 계정은 선택)
python -m pytest -q tests   # 27개 통과해야 해요
python backtest.py --refresh   # 처음 1회, 200종목 다운로드 (몇 분 걸려요)
python bot.py --force          # 첫 실행 → dashboard_kr.html 열어보기
./install_schedule.sh          # launchd 등록 (해제: --remove)
```
anaconda 파이썬을 쓰면 `PYTHON=~/anaconda3/bin/python ./install_schedule.sh`처럼 지정해요.

## 자주 쓰는 명령
| 명령 | 하는 일 |
|---|---|
| `python bot.py --bought 005930 71000 3` | 추천으로 산 종목 기록 (매도 신호·익절 참고에 쓰여요) |
| `python bot.py --half 005930` | 절반 익절했다고 표시 |
| `python bot.py --sold 005930` | 판 종목 기록 삭제 |
| `python bot.py --dashboard-only` | 대시보드만 다시 만들기 |
| `python bot.py --no-news` | 뉴스·공시 없이 빠르게 |
| `python backtest.py --pit` | 시점별 코스피 200으로 백테스트 (KRX 계정 필요) |

## 규칙 (미국 봇과 동일)
| 구분 | 기준 |
|---|---|
| 매수 추천 | 종가 기준 50일선이 200일선 상향 돌파. 3거래일 유지 |
| 매도 신호 | 데드크로스(3거래일 이내), 또는 보유 기록 종목이 하락 추세 |
| 익절 참고 | +30% 이상 & RSI(14, Wilder) 70 이상 → 절반 |
| 기술점수 0~100 | 크로스 신선도, RSI 구간, 거래량, 52주 고점 거리, 200일선 기울기. 후보 순서만 정해요 |
| 수급 | 외국인+기관 20일 순매수 ÷ 20일 평균 거래대금. KRX 계정 있을 때만 |
| 리스크 자동 표시 | RSI 80 초과, 악재 공시(유상증자·CB·감사의견·관리종목·소송 등), 20일 순매도 강함 |
| 뉴스·공시 | 추천팀이 가감점과 보류 판단에만 써요. 뉴스만으로 새 종목을 추천하지 않아요 |

## 백테스트 조건
- 다음 날 시가 체결, 종목별 동일 금액 sleeve 방식 (소수점 주식으로 계산)
- 수수료 0.015% + 슬리피지 0.05% (매수·매도 각각), 매도 시 거래세+농특세 0.20% (2026년 코스피 기준)
- 소액주주 국내주식 양도세 없음으로 처리
- 기본은 현재 구성 종목이라 **생존자 편향**이 있어요. 방식끼리 비교하는 용도로 봐요.

## 폴더
```
config.py  universe.py  data.py  strategy.py  news.py
bot.py  dashboard.py  backtest.py  team_prompt.md  install_schedule.sh
state/     kr_latest.json, snapshots/, ledger.json, last_run.json, universe.json, names.json
reports/   kr_team_latest.md, kr_team_<날짜>.md, kr_backtest_*.{json,csv,png}
data_cache/  종목별 일봉 캐시      logs/  launchd 로그, last_error.txt
tests/     test_core.py, test_bot.py, test_backtest.py
```

## 원칙
- 키와 `.env`는 공유하지 않아요. 채팅에 붙여 넣지 않아요.
- 추천과 회의록은 참고용이에요. 수익은 보장되지 않아요.
