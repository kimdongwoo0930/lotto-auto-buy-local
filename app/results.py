"""구매 결과(당첨) 확인.

동행복권 마이페이지 구매내역(dhapi의 LotteryClient.show_buy_list)에는
당첨결과/당첨금이 이미 계산되어 들어있다. 그래서 당첨번호를 따로 받아와서
직접 비교하는 로직 없이, 그 내역에서 해당 회차 항목을 찾아 그대로 쓴다.

주의: 이 방식은 "구매 시점에 있었던 주문 한 줄"의 결과를 통째로 반환한다.
lotto645를 한 번에 여러 게임 구매했다면, 게임별 개별 등수가 아니라
그 주문 전체에 대한 당첨결과/당첨금(합산)만 나온다. Phase 1 알림 목적으로는
충분하지만, 게임별 상세 등수가 필요해지면 나중에 다시 봐야 한다.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

from dhapi.domain.user import User
from dhapi.port.lottery_client import LotteryClient

from app.config import settings

logger = logging.getLogger(__name__)


@dataclass
class CheckResult:
    lottery_name: str
    round: str
    numbers: str
    win_result: str  # "당첨" | "낙첨" | "미추첨" | "정보없음"
    prize: str  # "1,000원" | "-"
    draw_date: str


class _BuyListCapturingEndpoint:
    """LotteryClient가 원래 표로 출력하던 구매내역을 붙잡아두는 endpoint."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def print_result_of_show_buy_list(self, data: list[dict], output_format: str, start_date: str, end_date: str) -> None:
        for table in data:
            headers = table.get("headers", [])
            for row in table.get("rows", []):
                self.rows.append(dict(zip(headers, row)))


def _fetch_recent_purchases() -> list[dict]:
    """최근 14일 구매내역을 읽기 전용으로 가져온다 (dhapi 기본 조회기간)."""
    user = User(settings.dhlottery_id, settings.dhlottery_password)
    endpoint = _BuyListCapturingEndpoint()
    client = LotteryClient(user, endpoint)  # 생성 시점에 로그인
    client.show_buy_list()
    return endpoint.rows


def _find_result(round_no: int, lottery_keyword: str) -> CheckResult | None:
    for row in _fetch_recent_purchases():
        if lottery_keyword in row.get("복권명", "") and row.get("회차", "").strip() == str(round_no):
            return CheckResult(
                lottery_name=row.get("복권명", ""),
                round=row.get("회차", ""),
                numbers=row.get("선택번호/복권번호", ""),
                win_result=row.get("당첨결과", "정보없음"),
                prize=row.get("당첨금", "-"),
                draw_date=row.get("추첨일", ""),
            )
    return None


def check_lotto645_result(round_no: int) -> CheckResult | None:
    """lotto645 특정 회차의 결과를 구매내역에서 찾아 반환 (없으면 None)."""
    logger.info("lotto645 결과 확인 시작 (round=%s)", round_no)
    result = _find_result(round_no, "로또6/45")
    if result is None:
        logger.warning("lotto645 %s회 구매내역을 찾지 못했습니다.", round_no)
    return result


def check_win720_result(round_no: int) -> CheckResult | None:
    """win720 특정 회차의 결과를 구매내역에서 찾아 반환 (없으면 None)."""
    logger.info("win720 결과 확인 시작 (round=%s)", round_no)
    result = _find_result(round_no, "연금복권")
    if result is None:
        logger.warning("win720 %s회 구매내역을 찾지 못했습니다.", round_no)
    return result
