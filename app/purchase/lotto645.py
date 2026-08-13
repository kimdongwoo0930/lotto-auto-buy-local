"""동행복권 로또 6/45 자동구매.

dhapi(v4.2.4, https://github.com/roeniss/dhlottery-api)의 CLI를 그대로 쓰지
않고 내부 컴포넌트(LotteryClient)를 직접 가져다 쓴다. 이유:

  1. CLI는 로그인정보를 ~/.dhapi/credentials TOML 파일에서 읽고, 없으면
     stdin으로 대화형 입력을 받는다 → 스케줄러/도커(비대화형)에서는 못 쓴다.
     대신 User 객체를 .env 기반 settings로 직접 만들어서 넘긴다.
  2. CLI는 구매 결과를 표(rich table)로 화면에 출력만 하고 리턴하지 않는다.
     LotteryClient는 결과를 "endpoint" 객체의 print_result_of_* 메서드에
     넘기는 구조라, 출력 대신 캡처만 하는 우리 endpoint를 대신 넘긴다.

주의: LotteryClient는 생성 시점에 바로 실제 로그인을 수행한다(네트워크 호출).
      즉 이 모듈의 buy_lotto645()를 호출하는 순간 dhlottery.co.kr에 실제
      로그인 + 구매 요청이 나간다. 테스트 시 주의할 것.

dhapi는 내부 구조가 안정된 공개 API가 아니므로, 버전을 올릴 때는
requirements.txt의 dhapi 버전을 고정한 채로 이 파일과의 호환 여부를 먼저
확인해야 한다.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from dhapi.domain.lotto645_ticket import Lotto645Ticket
from dhapi.domain.user import User
from dhapi.port.lottery_client import LotteryClient

from app.config import settings
from app.purchase.types import PurchaseResult

logger = logging.getLogger(__name__)

KST = ZoneInfo("Asia/Seoul")
_FIRST_ROUND_DATE = date(2002, 12, 7)  # 1회차 추첨일 (매주 토요일)
_TICKET_PRICE = 1000


class _ResultCapturingEndpoint:
    """LotteryClient가 원래 stdout에 출력하던 결과를 그냥 붙잡아두는 endpoint.

    LotteryClient가 duck-typing으로 요구하는 메서드만 구현한다.
    구매(print_result_of_buy_lotto645)와 잔액조회(print_result_of_show_balance)
    둘 다 같은 endpoint/세션으로 처리해서, 구매 후 잔액 조회 시 재로그인이
    필요 없게 한다.
    """

    def __init__(self) -> None:
        self.slots: list[dict] | None = None
        self.available_balance: int | None = None

    def print_result_of_buy_lotto645(self, slots: list[dict]) -> None:
        self.slots = slots

    def print_result_of_show_balance(
        self, *, 총예치금, 구매가능금액, 예약구매금액, 출금신청중금액, 구매불가능금액, 최근1달누적구매금액
    ) -> None:
        self.available_balance = 구매가능금액


def current_round() -> int:
    """dhapi LotteryClient._get_round()와 동일한 계산식.

    LotteryClient가 회차를 리턴해주지 않아서(끝내 endpoint로도 안 넘어옴)
    동일 로직을 복제해서 별도로 계산한다. 토요일 저녁(추첨 이후)에 호출해도
    그날 추첨된 회차를 그대로 가리킨다 (results.py에서 결과확인 시 재사용).
    """
    today = datetime.now(KST).date()
    days_until_saturday = (5 - today.weekday()) % 7
    this_saturday = today + timedelta(days=days_until_saturday)
    weeks_passed = (this_saturday - _FIRST_ROUND_DATE).days // 7
    return 1 + weeks_passed


def buy_lotto645() -> PurchaseResult:
    """로또 6/45 자동구매 1회 실행 (자동모드, LOTTO645_BUY_COUNT 게임 수만큼).

    Returns:
        PurchaseResult: 구매 성공/실패 및 결과 정보. 예외는 여기서 삼키고
        status="fail"로 변환해서 반환한다 (스케줄러가 죽지 않도록).
    """
    count = settings.lotto645_buy_count
    round_number = current_round()
    logger.info("lotto645 구매 시작 (round=%s, games=%s)", round_number, count)

    try:
        user = User(settings.dhlottery_id, settings.dhlottery_password)
        endpoint = _ResultCapturingEndpoint()
        client = LotteryClient(user, endpoint)  # 생성 시점에 실제 로그인 수행

        tickets = Lotto645Ticket.create_auto_tickets(count=count)
        client.buy_lotto645(tickets)  # 실제 구매 요청

        try:
            client.show_balance()  # 같은 세션 재사용, 재로그인 없음
        except Exception:
            logger.warning("구매 후 잔액 조회 실패 (구매 자체는 성공)", exc_info=True)

        numbers = [[int(n) for n in slot["numbers"]] for slot in (endpoint.slots or [])]
        logger.info("lotto645 구매 성공 (round=%s, games=%s)", round_number, len(numbers))
        return PurchaseResult(
            type="lotto645",
            round=round_number,
            numbers=numbers,
            amount=_TICKET_PRICE * count,
            status="success",
            balance_after=endpoint.available_balance,
        )
    except Exception as e:
        logger.exception("lotto645 구매 실패")
        return PurchaseResult(
            type="lotto645",
            round=round_number,
            status="fail",
            message=str(e),
        )
