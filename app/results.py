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

# 연금복권 720+ 회차별 당첨번호 조회 (공개 API, 로그인 불필요)
_WIN720_WINNING_URL = "https://www.dhlottery.co.kr/pt720/selectPstPt720Info.do"
_WIN720_WINNING_HEADERS = {**_LOTTO645_WINNING_HEADERS, "Referer": "https://www.dhlottery.co.kr/pt720/result"}

# 구매내역의 번호 원문 한 줄: "[A] 자동: 8 22 32 33 35 36" (수동/반자동 포함)
LOTTO_LINE_RE = re.compile(r"^\[(?P<slot>[A-E])\]\s*(?:자동|수동|반자동)\s*:\s*(?P<nums>.+)$")

# 연금복권 구매내역의 번호 원문 한 줄: "2:633888" (조:6자리 번호)
WIN720_LINE_RE = re.compile(r"^(?P<group>\d+):(?P<number>\d+)$")


@dataclass
class WinningNumbers:
    """로또 6/45 특정 회차의 당첨번호."""

    round: int
    numbers: list[int]  # 당첨번호 6개 (보너스 제외)
    bonus: int
    draw_date: str  # "20261010"


@dataclass
class Win720WinningNumbers:
    """연금복권 720+ 특정 회차의 당첨번호."""

    round: int
    group: int  # 1등 조
    number: str  # 1등 6자리 번호 (앞자리 0 유지)
    bonus: str  # 보너스 6자리 번호 (조 무관)
    draw_date: str  # "20261203"


@dataclass
class CheckResult:
    lottery_name: str
    round: str
    numbers: str
    win_result: str  # "당첨" | "낙첨" | "미추첨" | "정보없음"
    prize: str  # "1,000원" | "-"
    draw_date: str
    winning: WinningNumbers | None = None  # lotto645 전용: 당첨번호 조회 실패 시 None
    winning720: Win720WinningNumbers | None = None  # win720 전용: 당첨번호 조회 실패 시 None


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


def _parse_amount(text: str) -> int:
    """"1,000원" -> 1000, "-" 같은 숫자 없는 값은 0."""
    digits = re.sub(r"\D", "", text or "")
    return int(digits) if digits else 0


def _find_result(round_no: int, lottery_keyword: str) -> CheckResult | None:
    """구매내역에서 해당 회차의 모든 행(연금복권은 티켓 한 장이 한 행)을 모아 하나의 결과로 합친다."""
    rows = [
        row
        for row in _fetch_recent_purchases()
        if lottery_keyword in row.get("복권명", "") and row.get("회차", "").strip() == str(round_no)
    ]
    if not rows:
        return None

    first = rows[0]
    results = [row.get("당첨결과", "정보없음") for row in rows]
    if "당첨" in results:
        win_result = "당첨"
    elif "미추첨" in results:
        win_result = "미추첨"
    elif all(r == "낙첨" for r in results):
        win_result = "낙첨"
    else:
        win_result = results[0]

    total = sum(_parse_amount(row.get("당첨금", "")) for row in rows)
    return CheckResult(
        lottery_name=first.get("복권명", ""),
        round=first.get("회차", ""),
        numbers="\n".join(row.get("선택번호/복권번호", "") for row in rows),
        win_result=win_result,
        prize=f"{total:,}원" if total else "-",
        draw_date=first.get("추첨일", ""),
    )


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


def fetch_win720_winning_numbers(round_no: int) -> Win720WinningNumbers | None:
    """win720 특정 회차의 당첨번호를 공개 API에서 조회한다.

    응답에는 여러 회차가 섞여 있으므로 해당 회차만 골라 쓴다. 조회에 실패하거나
    값이 없으면 None을 반환하며, 어떤 예외도 밖으로 던지지 않는다.
    """
    try:
        response = requests.get(
            _WIN720_WINNING_URL,
            params={"srchPsltEpsd": round_no},
            headers=_WIN720_WINNING_HEADERS,
            timeout=10,
        )
        response.raise_for_status()
        items = (response.json().get("data") or {}).get("result") or []
        rows = [i for i in items if int(i.get("psltEpsd") or 0) == round_no]

        first = next((i for i in rows if int(i.get("wnSqNo") or 0) == 1), None)
        bonus = next((i for i in rows if int(i.get("wnSqNo") or 0) == 21), None)
        if first is None or bonus is None:
            logger.warning("win720 %s회 당첨번호가 조회 목록에 없습니다.", round_no)
            return None

        raw_number = str(first.get("wnRnkVl") or "")
        raw_bonus = str(bonus.get("wnRnkVl") or "")
        number = raw_number.zfill(6)
        bonus_number = raw_bonus.zfill(6)
        group = int(first.get("wnBndNo") or 0)
        if not group or not raw_number.isdigit() or not raw_bonus.isdigit():
            logger.warning("win720 %s회 당첨번호가 아직 확정되지 않았습니다.", round_no)
            return None

        return Win720WinningNumbers(
            round=round_no,
            group=group,
            number=number,
            bonus=bonus_number,
            draw_date=str(first.get("psltRflYmd") or ""),
        )
    except Exception:
        logger.warning("win720 %s회 당첨번호 조회 실패", round_no, exc_info=True)
        return None


def parse_win720_tickets(numbers_text: str) -> list[tuple[int, str]]:
    """구매내역 번호 원문("2:633888" 줄들)을 [(2, "633888"), ...] 로 파싱한다. 파싱 안 되는 줄은 건너뛴다."""
    tickets: list[tuple[int, str]] = []
    for raw_line in (numbers_text or "").split("\n"):
        m = WIN720_LINE_RE.match(raw_line.strip())
        if m:
            tickets.append((int(m.group("group")), m.group("number")))
    return tickets


@dataclass
class Win720Rank:
    """연금복권 한 장의 판정 결과. label이 None이면 낙첨."""

    label: str | None  # "1등" | "2등" | "보너스" | "3등" ~ "7등"
    order: int | None  # 좋은 순서 (1등 < 2등 < 보너스 < 3등 < ... < 7등). 낙첨은 None
    trailing: int  # 1등 번호와 끝에서부터 연속으로 일치하는 자리 수
    bonus: bool  # 보너스 번호와 6자리가 모두 일치하는지


# 끝에서 N자리 일치 -> 등수 (3등=5자리 ... 7등=1자리)
_WIN720_TRAILING_RANK = {5: "3등", 4: "4등", 3: "5등", 2: "6등", 1: "7등"}
_WIN720_ORDER = ["1등", "2등", "보너스", "3등", "4등", "5등", "6등", "7등"]


def win720_rank_detail(rank: Win720Rank) -> str:
    """판정 결과의 설명 문구 ("끝 3자리 일치" 등)."""
    if rank.label is None:
        return "일치 없음"
    if rank.label == "1등":
        return "조+6자리 일치"
    if rank.label == "2등":
        return "6자리 일치"
    if rank.label == "보너스":
        return "보너스 일치"
    return f"끝 {rank.trailing}자리 일치"


def win720_rank(group: int, number: str, winning: Win720WinningNumbers) -> Win720Rank:
    """연금복권 한 장의 등수를 판정한다 (1등 -> 2등 -> 보너스 -> 3~7등 순서로 검사)."""
    trailing = 0
    for mine, win in zip(reversed(number), reversed(winning.number)):
        if mine != win:
            break
        trailing += 1
    bonus = number == winning.bonus

    if trailing == 6 and len(number) == 6:
        label = "1등" if group == winning.group else "2등"
    elif bonus:
        label = "보너스"
    else:
        label = _WIN720_TRAILING_RANK.get(trailing)

    order = _WIN720_ORDER.index(label) + 1 if label else None
    return Win720Rank(label=label, order=order, trailing=trailing, bonus=bonus)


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
        return None
    # 티켓별 등수 표시용 당첨번호 (실패해도 None이라 알림에는 영향 없음)
    result.winning720 = fetch_win720_winning_numbers(round_no)
    return result
