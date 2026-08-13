"""디스코드 봇 토큰으로 알림 전송 (Embed 포맷).

봇을 상시 띄워서 게이트웨이(웹소켓)에 연결해둘 필요 없이, REST API로
메시지 전송 요청 한 번만 날리는 fire-and-forget 방식이다.
(카카오 REST API의 액세스 토큰 만료 이슈를 피하려고 카카오 대신 디스코드 사용)

필요한 것:
    - DISCORD_TOKEN: 디스코드 개발자 포털에서 발급받은 봇 토큰
    - DISCORD_CHANNEL_ID: 메시지를 보낼 채널 ID (봇이 해당 채널에 메시지를 보낼 권한 필요)
"""
from __future__ import annotations

import logging
import re
from zoneinfo import ZoneInfo

import requests

from app.config import settings
from app.purchase.types import PurchaseResult
from app.results import CheckResult

logger = logging.getLogger(__name__)

_API_BASE = "https://discord.com/api/v10"
KST = ZoneInfo("Asia/Seoul")

_COLOR_SUCCESS = 0x2ECC71  # 초록 (구매 성공 / 당첨)
_COLOR_FAIL = 0xE74C3C  # 빨강 (구매 실패)
_COLOR_LOSE = 0x95A5A6  # 회색 (낙첨 / 정보없음)
_COLOR_PENDING = 0xF1C40F  # 노랑 (미추첨)

_TYPE_LABEL = {
    "lotto645": "🎰 로또 6/45",
    "win720": "💰 연금복권 720+",
}

_CHECK_RESULT_COLOR = {
    "당첨": _COLOR_SUCCESS,
    "낙첨": _COLOR_LOSE,
    "미추첨": _COLOR_PENDING,
}

# 구매내역(show_buy_list)이 주는 원문 형식을 파싱해서 예쁘게 다시 포맷한다.
# lotto645: "[A] 자동: 8 22 32 33 35 36" -> "`A` 08 · 22 · 32 · 33 · 35 · 36"
# win720:   "2:023750"                  -> "`2조` 023750"
_LOTTO_LINE_RE = re.compile(r"^\[(?P<slot>[A-E])\]\s*(?:자동|수동|반자동)\s*:\s*(?P<nums>.+)$")
_WIN720_LINE_RE = re.compile(r"^(?P<group>\d+):(?P<number>\d+)$")


def _format_check_numbers(check: CheckResult, lottery_type: str) -> str:
    lines = []
    for raw_line in (check.numbers or "").split("\n"):
        line = raw_line.strip()
        if not line:
            continue

        if lottery_type == "lotto645":
            m = _LOTTO_LINE_RE.match(line)
            if m:
                nums = " · ".join(f"{int(n):02d}" for n in m.group("nums").split())
                lines.append(f"`{m.group('slot')}` {nums}")
                continue
        elif lottery_type == "win720":
            m = _WIN720_LINE_RE.match(line)
            if m:
                lines.append(f"`{m.group('group')}조` {m.group('number')}")
                continue

        lines.append(line)  # 파싱 안 되는 형식이면 원문 그대로 (방어적)

    return "\n".join(lines) if lines else "-"


def _send_embed(embed: dict) -> None:
    if not settings.discord_token or not settings.discord_channel_id:
        logger.warning("DISCORD_TOKEN / DISCORD_CHANNEL_ID가 설정되지 않아 알림을 건너뜁니다.")
        return

    embed.setdefault("footer", {"text": "lotto-auto-buy-local"})
    url = f"{_API_BASE}/channels/{settings.discord_channel_id}/messages"
    headers = {"Authorization": f"Bot {settings.discord_token}"}

    response = requests.post(url, headers=headers, json={"embeds": [embed]}, timeout=10)
    response.raise_for_status()


def _format_numbers_field(result: PurchaseResult) -> str:
    if result.type == "lotto645":
        # [[8, 22, 32, 33, 35, 36], ...] -> "`A` 08 · 22 · 32 · 33 · 35 · 36"
        lines = []
        for i, nums in enumerate(result.numbers):
            label = chr(ord("A") + i)
            nums_str = " · ".join(f"{n:02d}" for n in nums)
            lines.append(f"`{label}` {nums_str}")
        return "\n".join(lines)

    # win720: [{"group": 1, "number": "880044"}, ...] -> "`1조` 880044"
    return "\n".join(f"`{t['group']}조` {t['number']}" for t in result.numbers)


def _build_purchase_embed(result: PurchaseResult) -> dict:
    label = _TYPE_LABEL.get(result.type, result.type)
    bought_at_kst = result.bought_at.astimezone(KST) if result.bought_at.tzinfo else result.bought_at.replace(tzinfo=KST)

    if result.status == "success":
        fields = [
            {"name": "회차", "value": f"{result.round}회", "inline": True},
            {"name": "금액", "value": f"{result.amount:,}원", "inline": True},
        ]
        if result.balance_after is not None:
            fields.append({"name": "잔여 예치금", "value": f"{result.balance_after:,}원", "inline": True})
        fields.append({"name": "번호", "value": _format_numbers_field(result), "inline": False})

        embed = {
            "title": f"{label} 자동구매 완료",
            "color": _COLOR_SUCCESS,
            "fields": fields,
        }
    else:
        embed = {
            "title": f"{label} 자동구매 실패",
            "color": _COLOR_FAIL,
            "description": result.message or "알 수 없는 오류",
        }

    embed["timestamp"] = bought_at_kst.isoformat()
    return embed


def notify_purchase_result(result: PurchaseResult) -> None:
    """구매 결과를 디스코드 채널로 Embed 카드 형태로 전송한다."""
    _send_embed(_build_purchase_embed(result))
    logger.info("구매 알림 전송 완료 (type=%s, status=%s)", result.type, result.status)


def _build_check_embed(check: CheckResult | None, lottery_type: str, round_no: int) -> dict:
    label = _TYPE_LABEL.get(lottery_type, lottery_type)

    if check is None:
        return {
            "title": f"{label} 당첨 확인",
            "color": _COLOR_LOSE,
            "description": f"{round_no}회 구매내역을 찾지 못했습니다.",
        }

    color = _CHECK_RESULT_COLOR.get(check.win_result, _COLOR_LOSE)
    return {
        "title": f"{label} 당첨 확인",
        "color": color,
        "fields": [
            {"name": "회차", "value": f"{check.round}회", "inline": True},
            {"name": "결과", "value": check.win_result, "inline": True},
            {"name": "당첨금", "value": check.prize, "inline": True},
            {"name": "번호", "value": _format_check_numbers(check, lottery_type), "inline": False},
        ],
    }


def notify_check_result(check: CheckResult | None, lottery_type: str, round_no: int) -> None:
    """당첨 확인 결과를 디스코드 채널로 전송한다."""
    _send_embed(_build_check_embed(check, lottery_type, round_no))
    logger.info("당첨 확인 알림 전송 완료 (type=%s, round=%s)", lottery_type, round_no)
