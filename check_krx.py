"""KRX 로그인 진단. 비밀번호는 출력하지 않아요. KRX 서버의 오류 코드와 메시지를 그대로 보여줘요."""
import config  # .env 읽기
import os
import requests
from pykrx.website.comm import auth

kid, kpw = os.getenv("KRX_ID", ""), os.getenv("KRX_PW", "")
print("아이디 길이:", len(kid), "/ 비밀번호 길이:", len(kpw),
      "/ 앞뒤 공백:", kid != kid.strip() or kpw != kpw.strip(), "/ 아이디에 @:", "@" in kid)
s = requests.Session()
auth.warmup_krx_session(s)
payload = {"mbrNm": "", "telNo": "", "di": "", "certType": "", "mbrId": kid, "pw": kpw}
h = {"User-Agent": auth.USER_AGENT, "Referer": auth.LOGIN_PAGE}
d = s.post(auth.LOGIN_URL, data=payload, headers=h, timeout=15).json()
print("1차 응답:", d.get("_error_code"), d.get("_error_message"))
if d.get("_error_code") == "CD011":
    payload["skipDup"] = "Y"
    d = s.post(auth.LOGIN_URL, data=payload, headers=h, timeout=15).json()
    print("중복 로그인 재시도:", d.get("_error_code"), d.get("_error_message"))
print("성공" if d.get("_error_code") == "CD001" else "실패")
