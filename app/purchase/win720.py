"""연금복권 720+ 자동구매.

dhapi가 win720(연금복권720+)을 지원하지 않아서, 예전 프로젝트
(lotto-auto-buy, GitHub Actions 버전)의 src/win720.py에서 이미 검증됐던
자체 구현을 이 프로젝트 구조에 맞게 포팅했다. dhapi와 무관하게
el.dhlottery.co.kr을 직접 호출하는 독립 구현이다 (RSA 로그인 + AES 암복호화).

주의: _Win720Client 생성 시점에 실제 로그인이 일어나고, buy_win720()을
호출하면 실제 구매까지 진행된다 (lotto645와 동일한 주의사항).
"""
from __future__ import annotations

import base64
import json
import logging
import random
import re
import time
from datetime import datetime, timedelta

import requests
from Crypto.Cipher import AES, PKCS1_v1_5
from Crypto.Hash import SHA256
from Crypto.Protocol.KDF import PBKDF2
from Crypto.PublicKey import RSA
from Crypto.Random import get_random_bytes

from app.config import settings
from app.purchase.types import PurchaseResult

logger = logging.getLogger(__name__)

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
_BLOCK_SIZE = 16
_ITERATION_COUNT = 1000
_TICKET_PRICE = 1000

# 연금복권720+ 회차 계산 기준점 (원본 구현 그대로 승계)
_BASE_ROUND_DATE = datetime(2024, 12, 26)
_BASE_ROUND = 243


def current_round() -> str:
    """연금복권720+ 현재 판매 중인 회차 (매주 목요일 추첨).

    구매(win720.py)와 결과확인(results.py) 양쪽에서 같이 쓴다. 목요일
    저녁(추첨 이후)에 호출해도 그날 추첨된 회차를 그대로 가리킨다
    (오늘이 목요일이면 days_ahead=0이라 today 자신이 기준이 되기 때문).
    """
    today = datetime.today().replace(hour=0, minute=0, second=0, microsecond=0)
    days_ahead = (3 - today.weekday()) % 7  # 3 = 목요일
    next_thursday = today + timedelta(days=days_ahead)
    weeks = (next_thursday - _BASE_ROUND_DATE).days // 7
    return str(_BASE_ROUND + weeks)


class _Win720Client:
    """el.dhlottery.co.kr 연금복권720+ 구매 클라이언트 (dhapi 미사용, 독립 구현)."""

    _BASE_URL = "https://www.dhlottery.co.kr"
    _RSA_KEY_URL = "https://www.dhlottery.co.kr/login/selectRsaModulus.do"
    _LOGIN_URL = "https://www.dhlottery.co.kr/login/securityLoginCheck.do"

    def __init__(self, username: str, password: str) -> None:
        self._username = username
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": _USER_AGENT})
        self._key_code = ""
        self._login(password)  # 생성 시점에 실제 로그인 (네트워크 호출)

    # ---- 로그인 ----
    def _rsa_encrypt(self, plain_text: str, modulus_hex: str, exponent_hex: str) -> str:
        n = int(modulus_hex, 16)
        e = int(exponent_hex, 16)
        key = RSA.construct((n, e))
        cipher = PKCS1_v1_5.new(key)
        return cipher.encrypt(plain_text.encode("utf-8")).hex()

    def _login(self, password: str) -> None:
        self._session.get(f"{self._BASE_URL}/", timeout=10)
        self._session.get(f"{self._BASE_URL}/login", timeout=10)

        rsa_resp = self._session.get(
            self._RSA_KEY_URL,
            headers={
                "Accept": "application/json",
                "X-Requested-With": "XMLHttpRequest",
                "Referer": f"{self._BASE_URL}/login",
            },
            timeout=10,
        )
        rsa_resp.raise_for_status()
        rsa_data = rsa_resp.json()
        if "data" not in rsa_data:
            raise RuntimeError(f"RSA 키 요청 실패: {rsa_data}")

        rsa_modulus = rsa_data["data"]["rsaModulus"]
        rsa_exponent = rsa_data["data"]["publicExponent"]

        encrypted_id = self._rsa_encrypt(self._username, rsa_modulus, rsa_exponent)
        encrypted_pw = self._rsa_encrypt(password, rsa_modulus, rsa_exponent)

        resp = self._session.post(
            self._LOGIN_URL,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Origin": self._BASE_URL,
                "Referer": f"{self._BASE_URL}/login",
            },
            data={"userId": encrypted_id, "userPswdEncn": encrypted_pw, "inpUserId": self._username},
            timeout=10,
            allow_redirects=True,
        )
        resp.raise_for_status()
        if "loginSuccess" not in resp.url:
            raise RuntimeError(f"로그인 실패했습니다. (최종 URL: {resp.url})")

        # 세션 안정화 + el.dhlottery.co.kr(연금복권 도메인) 세션 초기화
        self._session.get(f"{self._BASE_URL}/main", timeout=10)
        self._session.get(
            "https://el.dhlottery.co.kr/game/pension720/game.jsp",
            headers={"Referer": f"{self._BASE_URL}/"},
            timeout=10,
            allow_redirects=True,
        )

        sid = self._session.cookies.get("DHJSESSIONID", domain="el.dhlottery.co.kr") or self._session.cookies.get(
            "DHJSESSIONID", ""
        )
        if not sid:
            cookie_names = [c.name for c in self._session.cookies]
            raise RuntimeError(f"연금복권 로그인 실패: DHJSESSIONID를 못 받았습니다. (쿠키: {cookie_names})")
        self._key_code = sid

    # ---- el.dhlottery.co.kr 자체 AES 암복호화 (세션ID를 키로 사용) ----
    def _pad(self, s: str) -> str:
        pad_len = _BLOCK_SIZE - len(s) % _BLOCK_SIZE
        return s + chr(pad_len) * pad_len

    def _unpad(self, data: bytes) -> bytes:
        return data[: -data[-1]]

    def _enc_text(self, plain_text: str) -> str:
        salt = get_random_bytes(32)
        iv = get_random_bytes(16)
        key = PBKDF2(self._key_code[:32], salt, _BLOCK_SIZE, count=_ITERATION_COUNT, hmac_hash_module=SHA256)
        aes = AES.new(key, AES.MODE_CBC, iv)
        padded = self._pad(plain_text).encode("utf-8")
        return bytes.hex(salt) + bytes.hex(iv) + base64.b64encode(aes.encrypt(padded)).decode("utf-8")

    def _dec_text(self, enc_text: str) -> str:
        salt = bytes.fromhex(enc_text[0:64])
        iv = bytes.fromhex(enc_text[64:96])
        cipher_text = enc_text[96:]
        key = PBKDF2(self._key_code[:32], salt, _BLOCK_SIZE, count=_ITERATION_COUNT, hmac_hash_module=SHA256)
        aes = AES.new(key, AES.MODE_CBC, iv)
        decrypted = self._unpad(aes.decrypt(base64.b64decode(cipher_text)))
        try:
            return decrypted.decode("utf-8")
        except UnicodeDecodeError:
            try:
                return decrypted.decode("euc-kr")
            except UnicodeDecodeError:
                return f'{{"resultMsg": "복호화 실패 (Raw: {decrypted.hex()[:20]}...)"}}'

    def _req_headers(self) -> dict:
        return {
            "User-Agent": _USER_AGENT,
            "Connection": "keep-alive",
            "Origin": "https://el.dhlottery.co.kr",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Referer": "https://el.dhlottery.co.kr/game/pension720/game.jsp",
            "X-Requested-With": "XMLHttpRequest",
        }

    def _post_with_retry(self, url: str, data: dict, retries: int = 5) -> str:
        for attempt in range(retries):
            try:
                resp = self._session.post(url, headers=self._req_headers(), data=data, timeout=10)
                resp.raise_for_status()
                return resp.text
            except requests.RequestException:
                if attempt < retries - 1:
                    logger.warning("연금복권 요청 재시도 (%s/%s): %s", attempt + 1, retries, url)
                    time.sleep(2)
                else:
                    raise
        raise RuntimeError("unreachable")  # for 루프가 항상 return/raise로 끝남

    # ---- 구매 플로우: 자동번호 생성 → 주문 생성 → 결제 확정 ----
    def _make_auto_number(self, round_no: str) -> str:
        payload = (
            f"ROUND={round_no}&round={round_no}&LT_EPSD={round_no}&SEL_NO=&BUY_CNT="
            f"&AUTO_SEL_SET=SA&SEL_CLASS=&BUY_TYPE=A&ACCS_TYPE=01"
        )
        data = {"q": requests.utils.quote(self._enc_text(payload))}
        raw = self._post_with_retry("https://el.dhlottery.co.kr/makeAutoNo.do", data)

        q_val = json.loads(raw)["q"]
        decrypted = self._dec_text(q_val)
        if "resultMsg" in decrypted and ":" in decrypted:
            decrypted = re.sub(r'("resultMsg":\s*)([^",}]*)([,}])', r'\1"\2"\3', decrypted)

        number = json.loads(decrypted).get("selLotNo", "")
        if not number:
            msg = json.loads(decrypted).get("resultMsg", "알 수 없는 오류")
            raise RuntimeError(f"연금복권 번호 생성 실패: {msg}")
        return number

    def _order_request(self, round_no: str, number: str) -> tuple[str, str]:
        payload = f"ROUND={round_no}&round={round_no}&LT_EPSD={round_no}&AUTO_SEL_SET=SA&SEL_CLASS=&SEL_NO={number}&BUY_TYPE=M&BUY_CNT=5"
        data = {"q": requests.utils.quote(self._enc_text(payload))}
        raw = self._post_with_retry("https://el.dhlottery.co.kr/makeOrderNo.do", data)

        try:
            ret = json.loads(self._dec_text(json.loads(raw)["q"]))
            return ret["orderNo"], ret["orderDate"]
        except (json.JSONDecodeError, KeyError) as err:
            raise RuntimeError(f"주문 생성 응답 파싱 실패: {raw[:100]}...") from err

    def _confirm_purchase(self, round_no: str, number: str, order_no: str, order_date: str, groups: list[int]) -> dict:
        count = len(groups)
        buy_no = "".join(f"{g}{number}%2C" for g in groups)[:-3]
        buy_set_type = "%2C".join(["SA"] * count)
        buy_type = "%2C".join(["A"] * count) + "%2C"

        payload = (
            f"ROUND={round_no}&FLAG=&BUY_KIND=01&BUY_NO={buy_no}&BUY_CNT={count}"
            f"&BUY_SET_TYPE={buy_set_type}&BUY_TYPE={buy_type}&CS_TYPE=01"
            f"&orderNo={order_no}&orderDate={order_date}&TRANSACTION_ID=&WIN_DATE="
            f"&USER_ID={self._username}&PAY_TYPE=&resultErrorCode=&resultErrorMsg="
            f"&resultOrderNo=&WORKING_FLAG=true&NUM_CHANGE_TYPE="
            f"&auto_process=N&set_type=SA&classnum=&selnum=&buytype=M"
            f"&num1=&num2=&num3=&num4=&num5=&num6=&DSEC=34&CLOSE_DATE="
            f"&verifyYN=N&curdeposit=&curpay={count * _TICKET_PRICE}&DROUND={round_no}&DSEC=0"
            f"&CLOSE_DATE=&verifyYN=N&lotto720_radio_group=on"
        )
        data = {"q": requests.utils.quote(self._enc_text(payload))}
        raw = self._post_with_retry("https://el.dhlottery.co.kr/connPro.do", data)

        try:
            return json.loads(self._dec_text(json.loads(raw)["q"]))
        except (json.JSONDecodeError, KeyError) as err:
            raise RuntimeError(f"구매 확정 응답 파싱 실패: {raw[:100]}...") from err

    def get_available_balance(self) -> int | None:
        """구매가능금액(원)을 조회한다. 기존 로그인 세션을 그대로 재사용한다.

        dhapi의 LotteryClient.show_balance()와 동일한 엔드포인트를 쓴다
        (win720은 dhapi를 안 쓰므로 직접 호출).
        """
        try:
            resp = self._session.get(
                "https://www.dhlottery.co.kr/mypage/selectUserMndp.do",
                headers={
                    "Accept": "application/json, text/javascript, */*; q=0.01",
                    "X-Requested-With": "XMLHttpRequest",
                    "Referer": "https://www.dhlottery.co.kr/mypage/home",
                },
                timeout=10,
            )
            resp.raise_for_status()
            user_mndp = resp.json().get("data", {}).get("userMndp", {})
            return user_mndp.get("crntEntrsAmt", 0) or 0
        except Exception:
            logger.warning("구매 후 잔액 조회 실패 (구매 자체는 성공)", exc_info=True)
            return None

    def buy(self, count: int) -> dict:
        """연금복권 count장 구매 (1~5조 중 count개, 동일 번호로).

        Returns:
            dict: {"round": int, "number": "123456", "tickets": [{"group": int, "number": str}, ...]}
        """
        count = max(1, min(5, count))
        round_no = current_round()

        number = self._make_auto_number(round_no)
        groups = sorted(random.sample(range(1, 6), count))

        order_no, order_date = self._order_request(round_no, number)
        result = self._confirm_purchase(round_no, number, order_no, order_date, groups)

        # 실제 응답 형태 (실구매 테스트로 확인, 2026-08-13):
        # {"resultCode": "100", "saleCnt": "1", "failCnt": "0", "resultMsg": {"resultCode": "100", ...}, ...}
        # resultCode == "100" 이 성공(dhapi의 lotto645 판정 방식과 동일), failCnt는 0이어야 전량 성공.
        fail_cnt = int(result.get("failCnt") or 0)
        if result.get("resultCode") != "100" or fail_cnt != 0:
            raise RuntimeError(f"연금복권 구매 실패: {result}")

        return {
            "round": int(round_no),
            "number": number,
            "tickets": [{"group": g, "number": number} for g in groups],
        }


def buy_win720() -> PurchaseResult:
    """연금복권 720+ 자동구매 1회 실행 (WIN720_BUY_COUNT 장 수만큼).

    Returns:
        PurchaseResult: 구매 성공/실패 및 결과 정보. 예외는 여기서 삼키고
        status="fail"로 변환해서 반환한다 (스케줄러가 죽지 않도록).
    """
    count = settings.win720_buy_count
    logger.info("win720 구매 시작 (tickets=%s)", count)

    try:
        client = _Win720Client(settings.dhlottery_id, settings.dhlottery_password)
        result = client.buy(count)
        balance_after = client.get_available_balance()

        logger.info("win720 구매 성공 (round=%s, tickets=%s)", result["round"], len(result["tickets"]))
        return PurchaseResult(
            type="win720",
            round=result["round"],
            numbers=result["tickets"],
            amount=_TICKET_PRICE * len(result["tickets"]),
            status="success",
            balance_after=balance_after,
        )
    except Exception as e:
        logger.exception("win720 구매 실패")
        return PurchaseResult(type="win720", status="fail", message=str(e))
