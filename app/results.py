"""구매 결과(당첨) 확인.

동행복권 마이페이지 구매내역(dhapi의 LotteryClient.show_buy_list)에는
당첨결과/당첨금이 이미 계산되어 들어있다. 주문 단위의 당첨결과/당첨금은
여전히 그 내역(구매내역)에서 해당 회차 항목을 찾아 그대로 쓴다.

lotto645는 한 번에 여러 게임을 구매하면 구매내역에 주문 전체의 합산 결과만
나오므로, 게임별 상세를 보여주기 위해 당첨번호를 공개 API
(selectPstLt645InfoNew.do)에서 따로 가져오고, 게임별 등수와 일치 번호는
로컬에서 계산한다(lotto645_rank). 이는 표시용일 뿐이며 당첨금은 계속
구매내역의 값을 사용한다.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import requests
from dhapi.domain.user import User
from dhapi.port.lottery_client import LotteryClient

from app.config import settings

logger = logging.getLogger(__name__)

# 로또 6/45 회차별 당첨번호 조회 (공개 API, 로그인 불필요)
_LOTTO645_WINNING_URL = "https://www.dhlottery.co.kr/lt645/selectPstLt645InfoNew.do"
_LOTTO645_WINNING_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "X-Requested-With": "XMLHttpRequest",
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Referer": "https://www.dhlottery.co.kr/lt645/result",
}

# 구매내역의 번호 원문 한 줄: "[A] 자동: 8 22 32 33 35 36" (수동/반자동 포함)
LOTTO_LINE_RE = re.compile(r"^\[(?P<slot>[A-E])\]\s*(?:자동|수동|반자동)\s*:\s*(?P<nums>.+)$")


@dataclass
class WinningNumbers:
    """로또 6/45 특정 회차의 당첨번호."""

    round: int
    numbers: list[int]  # 당첨번호 6개 (보너스 제외)
    bonus: int
    draw_date: str  # "20261010"


@dataclass
class CheckResult:
    lottery_name: str
    round: str
    numbers: str
    win_result: str  # "당첨" | "낙첨" | "미추첨" | "정보없음"
    prize: str  # "1,000원" | "-"
    draw_date: str
    winning: WinningNumbers | None = None  # lotto645 전용: 당첨번호 조회 실패 시 None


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


def fetch_lotto645_winning_numbers(round_no: int) -> WinningNumbers | None:
    """lotto645 특정 회차의 당첨번호를 공개 API에서 조회한다.

    아직 추첨 전이거나 조회에 실패하면 None을 반환한다. 당첨 확인 알림은
    이 조회가 실패해도 반드시 나가야 하므로 어떤 예외도 밖으로 던지지 않는다.
    """
    try:
        response = requests.get(
            _LOTTO645_WINNING_URL,
            params={"srchDir": "center", "srchLtEpsd": round_no},
            headers=_LOTTO645_WINNING_HEADERS,
            timeout=10,
        )
        response.raise_for_status()
        items = (response.json().get("data") or {}).get("list") or []

        item = next((i for i in items if int(i.get("ltEpsd") or 0) == round_no), None)
        if item is None:
            logger.warning("lotto645 %s회 당첨번호가 조회 목록에 없습니다.", round_no)
            return None

        numbers = [int(item.get(f"tm{n}WnNo") or 0) for n in range(1, 7)]
        bonus = int(item.get("bnsWnNo") or 0)
        if not all(numbers) or not bonus:
            logger.warning("lotto645 %s회 당첨번호가 아직 확정되지 않았습니다.", round_no)
            return None

        return WinningNumbers(
            round=round_no,
            numbers=numbers,
            bonus=bonus,
            draw_date=str(item.get("ltRflYmd") or ""),
        )
    except Exception:
        logger.warning("lotto645 %s회 당첨번호 조회 실패", round_no, exc_info=True)
        return None


def parse_lotto645_games(numbers_text: str) -> list[tuple[str, list[int]]]:
    """구매내역 번호 원문을 [("A", [8, 22, ...]), ...] 로 파싱한다. 파싱 안 되는 줄은 건너뛴다."""
    games: list[tuple[str, list[int]]] = []
    for raw_line in (numbers_text or "").split("\n"):
        m = LOTTO_LINE_RE.match(raw_line.strip())
        if not m:
            continue
        try:
            nums = [int(n) for n in m.group("nums").split()]
        except ValueError:
            continue
        games.append((m.group("slot"), nums))
    return games


def lotto645_rank(game: list[int], winning: WinningNumbers) -> tuple[int | None, int, bool]:
    """한 게임의 (등수, 일치 개수, 보너스 일치 여부)를 반환한다. 등수는 낙첨이면 None.

    일치 개수는 당첨번호 6개 기준이며 보너스는 포함하지 않는다.
    """
    match_count = len(set(game) & set(winning.numbers))
    bonus_matched = winning.bonus in game

    if match_count == 6:
        rank = 1
    elif match_count == 5 and bonus_matched:
        rank = 2
    elif match_count == 5:
        rank = 3
    elif match_count == 4:
        rank = 4
    elif match_count == 3:
        rank = 5
    else:
        rank = None
    return rank, match_count, bonus_matched


def check_lotto645_result(round_no: int) -> CheckResult | None:
    """lotto645 특정 회차의 결과를 구매내역에서 찾아 반환 (없으면 None)."""
    logger.info("lotto645 결과 확인 시작 (round=%s)", round_no)
    result = _find_result(round_no, "로또6/45")
    if result is None:
        logger.warning("lotto645 %s회 구매내역을 찾지 못했습니다.", round_no)
        return None
    # 게임별 등수 표시용 당첨번호 (실패해도 None이라 알림에는 영향 없음)
    result.winning = fetch_lotto645_winning_numbers(round_no)
    return result


def check_win720_result(round_no: int) -> CheckResult | None:
    """win720 특정 회차의 결과를 구매내역에서 찾아 반환 (없으면 None)."""
    logger.info("win720 결과 확인 시작 (round=%s)", round_no)
    result = _find_result(round_no, "연금복권")
    if result is None:
        logger.warning("win720 %s회 구매내역을 찾지 못했습니다.", round_no)
    return result
