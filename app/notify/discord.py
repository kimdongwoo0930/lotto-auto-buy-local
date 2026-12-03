"""디스코드 봇 토큰으로 알림 전송 (Embed 포맷).

봇을 상시 띄워서 게이트웨이(웹소켓)에 연결해둘 필요 없이, REST API로
메시지 전송 요청 한 번만 날리는 fire-and-forget 방식이다.
(카카오 REST API의 액세스 토큰 만료 이슈를 피하려고 카카오 대신 디스코드 사용)

필요한 것:
    - DISCORD_TOKEN: 디스코드 개발자 포털에서 발급받은 봇 토큰
    - DISCORD_CHANNEL_ID: 메시지를 보낼 채널 ID (봇이 해당 채널에 메시지를 보낼 권한 필요)
"""
from __future__ import annotations

import json
import logging
import re
from zoneinfo import ZoneInfo

import requests

from app.config import settings
from app.purchase.types import PurchaseResult
from app.results import (
    LOTTO_LINE_RE,
    WIN720_LINE_RE,
    CheckResult,
    WinningNumbers,
    Win720WinningNumbers,
    lotto645_rank,
    parse_lotto645_games,
    parse_win720_tickets,
    win720_rank,
    win720_rank_detail,
)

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

_FIELD_VALUE_MAX = 1024  # 디스코드 embed field value 최대 길이

# 구매내역(show_buy_list)이 주는 원문 형식을 파싱해서 예쁘게 다시 포맷한다.
# lotto645: "[A] 자동: 8 22 32 33 35 36" -> "`A` 08 · 22 · 32 · 33 · 35 · 36"
#           (파싱 정규식 LOTTO_LINE_RE는 app.results에 있다)
# win720:   "2:023750"                  -> "`2조` 023750"
#           (파싱 정규식 WIN720_LINE_RE도 app.results에 있다)


def _format_check_numbers(check: CheckResult, lottery_type: str) -> str:
    lines = []
    for raw_line in (check.numbers or "").split("\n"):
        line = raw_line.strip()
        if not line:
            continue

        if lottery_type == "lotto645":
            m = LOTTO_LINE_RE.match(line)
            if m:
                nums = " · ".join(f"{int(n):02d}" for n in m.group("nums").split())
                lines.append(f"`{m.group('slot')}` {nums}")
                continue
        elif lottery_type == "win720":
            m = WIN720_LINE_RE.match(line)
            if m:
                lines.append(f"`{m.group('group')}조` {m.group('number')}")
                continue

        lines.append(line)  # 파싱 안 되는 형식이면 원문 그대로 (방어적)

    return "\n".join(lines) if lines else "-"


def _field_value(text: str) -> str:
    """embed field value 제약(비어있지 않음, 1024자 이하)을 지키도록 보정한다."""
    text = (text or "").strip()
    if not text:
        return "-"
    if len(text) > _FIELD_VALUE_MAX:
        text = text[: _FIELD_VALUE_MAX - 1] + "…"
    return text


def _format_winning_numbers(winning: WinningNumbers) -> str:
    nums = " · ".join(f"{n:02d}" for n in winning.numbers)
    return f"{nums} + 보너스 {winning.bonus:02d}"


def _format_lotto645_game(slot: str, game: list[int], winning: WinningNumbers) -> tuple[str, int | None]:
    """게임 한 줄을 (표시 문자열, 등수)로 만든다. 당첨번호는 굵게, 2등의 보너스는 밑줄."""
    rank, match_count, _ = lotto645_rank(game, winning)

    parts = []
    for n in game:
        text = f"{n:02d}"
        if n in winning.numbers:
            text = f"**{text}**"
        elif rank == 2 and n == winning.bonus:
            text = f"__{text}__"
        parts.append(text)

    if rank is None:
        suffix = "낙첨"
    else:
        suffix = f"🎉 **{rank}등**"
    detail = "5개+보너스" if rank == 2 else f"{match_count}개 일치"
    return f"`{slot}` {' · '.join(parts)} → {suffix} ({detail})", rank


def _format_lotto645_check_numbers(check: CheckResult, winning: WinningNumbers) -> tuple[str, int | None]:
    """게임별 등수/일치번호 강조가 들어간 번호 필드와, 전체 게임 중 최고 등수를 반환한다."""
    lines = []
    best: int | None = None
    for raw_line in (check.numbers or "").split("\n"):
        line = raw_line.strip()
        if not line:
            continue

        games = parse_lotto645_games(line)
        if not games:
            lines.append(line)  # 파싱 안 되는 형식이면 원문 그대로 (방어적)
            continue

        slot, game = games[0]
        text, rank = _format_lotto645_game(slot, game, winning)
        lines.append(text)
        if rank is not None and (best is None or rank < best):
            best = rank

    return "\n".join(lines), best


def _format_win720_ticket(group: int, number: str, winning: Win720WinningNumbers) -> tuple[str, int | None, str | None]:
    """티켓 한 줄을 (표시 문자열, 등수 순서, 등수 라벨)로 만든다. 일치한 끝자리는 굵게(1등/2등/보너스는 전부)."""
    rank = win720_rank(group, number, winning)
    if rank.label is None:
        return f"`{group}조` {number} → 낙첨", None, None

    if rank.label in ("1등", "2등", "보너스"):
        digits = f"**{number}**"
    else:
        digits = f"{number[:-rank.trailing]}**{number[-rank.trailing:]}**"
    return f"`{group}조` {digits} → 🎉 **{rank.label}** ({win720_rank_detail(rank)})", rank.order, rank.label


def _format_win720_check_numbers(check: CheckResult, winning: Win720WinningNumbers) -> tuple[str, str | None]:
    """티켓별 등수 표시가 들어간 번호 필드와, 전체 티켓 중 최고 등수 라벨을 반환한다."""
    lines = []
    best_order: int | None = None
    best_label: str | None = None
    for raw_line in (check.numbers or "").split("\n"):
        line = raw_line.strip()
        if not line:
            continue

        tickets = parse_win720_tickets(line)
        if not tickets:
            lines.append(line)  # 파싱 안 되는 형식이면 원문 그대로 (방어적)
            continue

        text, order, label = _format_win720_ticket(*tickets[0], winning)
        lines.append(text)
        if order is not None and (best_order is None or order < best_order):
            best_order, best_label = order, label

    return "\n".join(lines), best_label


def _send_embed(embed: dict, files: list[tuple[str, bytes, str]] | None = None) -> None:
    """embed를 전송한다. files((파일명, 바이트, content_type) 목록)가 있으면 multipart로 첨부한다."""
    if not settings.discord_token or not settings.discord_channel_id:
        logger.warning("DISCORD_TOKEN / DISCORD_CHANNEL_ID가 설정되지 않아 알림을 건너뜁니다.")
        return

    embed.setdefault("footer", {"text": "lotto-auto-buy-local"})
    url = f"{_API_BASE}/channels/{settings.discord_channel_id}/messages"
    headers = {"Authorization": f"Bot {settings.discord_token}"}

    if files:
        payload = {
            "embeds": [embed],
            "attachments": [{"id": i, "filename": filename} for i, (filename, _, _) in enumerate(files)],
        }
        response = requests.post(
            url,
            headers=headers,
            data={"payload_json": json.dumps(payload)},
            files={f"files[{i}]": (filename, content, ctype) for i, (filename, content, ctype) in enumerate(files)},
            timeout=10,
        )
    else:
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


def _build_purchase_message(result: PurchaseResult) -> tuple[dict, list[tuple[str, bytes, str]] | None]:
    """구매 알림 (embed, 첨부파일 목록)을 만든다.

    구매 성공이고 번호가 있으면 공 이미지를 렌더링해 첨부하고 "번호" 텍스트 필드는 뺀다.
    그 외(실패 알림 포함)이거나 렌더링이 실패하면 기존 텍스트 embed를 그대로 쓰고 첨부는 없다(None).
    """
    embed = _build_purchase_embed(result)
    if result.status != "success" or not result.numbers:
        return embed, None

    try:
        # Pillow가 없거나 깨져 있어도 알림 자체는 나가도록 import도 try 안에서 한다.
        from app.notify.lotto_image import render_lotto645_purchase_image, render_win720_purchase_image

        if result.type == "lotto645":
            png = render_lotto645_purchase_image(result.numbers)
        elif result.type == "win720":
            png = render_win720_purchase_image(result.numbers)
        else:
            return embed, None
    except Exception:
        logger.warning("구매 알림 이미지 생성에 실패해 텍스트 embed로 대체합니다.", exc_info=True)
        return embed, None

    filename = f"{result.type}_buy_{result.round if result.round is not None else 'x'}.png"
    embed["fields"] = [f for f in embed["fields"] if f["name"] != "번호"]
    embed["image"] = {"url": f"attachment://{filename}"}
    return embed, [(filename, png, "image/png")]


def notify_purchase_result(result: PurchaseResult) -> None:
    """구매 결과를 디스코드 채널로 Embed 카드 형태로 전송한다."""
    embed, files = _build_purchase_message(result)
    _send_embed(embed, files)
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
    title = f"{label} 당첨 확인"
    fields = [
        {"name": "회차", "value": _field_value(f"{check.round}회"), "inline": True},
        {"name": "결과", "value": _field_value(check.win_result), "inline": True},
        {"name": "당첨금", "value": _field_value(check.prize), "inline": True},
    ]

    if lottery_type == "lotto645" and check.winning is not None:
        numbers_text, best = _format_lotto645_check_numbers(check, check.winning)
        fields.append({"name": "당첨번호", "value": _field_value(_format_winning_numbers(check.winning)), "inline": False})
        fields.append({"name": "번호", "value": _field_value(numbers_text), "inline": False})
        if best is not None:
            title = f"{title} — 🎉 {best}등 당첨!"
            color = _COLOR_SUCCESS
    elif lottery_type == "win720" and check.winning720 is not None:
        winning = check.winning720
        numbers_text, best_label = _format_win720_check_numbers(check, winning)
        fields.append({"name": "당첨번호", "value": _field_value(f"`{winning.group}조` {winning.number} · 보너스 {winning.bonus}"), "inline": False})
        fields.append({"name": "번호", "value": _field_value(numbers_text), "inline": False})
        if best_label is not None:
            title = f"{title} — 🎉 {best_label} 당첨!"
            color = _COLOR_SUCCESS
    else:
        fields.append({"name": "번호", "value": _field_value(_format_check_numbers(check, lottery_type)), "inline": False})

    return {"title": title, "color": color, "fields": fields}


def _build_check_message(
    check: CheckResult | None, lottery_type: str, round_no: int
) -> tuple[dict, list[tuple[str, bytes, str]] | None]:
    """당첨 확인 (embed, 첨부파일 목록)을 만든다.

    lotto645(당첨번호 있음) / win720(당첨번호 있음)이면 공 이미지를 렌더링해 첨부한다. 이 경우
    텍스트 필드인 "당첨번호"/"번호"는 이미지에 들어가므로 뺀다. 렌더링이 실패하면 기존 텍스트
    embed로 폴백하며 첨부파일은 없다(None).
    """
    embed = _build_check_embed(check, lottery_type, round_no)
    if check is None:
        return embed, None
    if lottery_type == "lotto645" and check.winning is not None:
        render_round = check.winning.round
    elif lottery_type == "win720" and check.winning720 is not None:
        render_round = check.winning720.round
    else:
        return embed, None

    try:
        # Pillow가 없거나 깨져 있어도 알림 자체는 나가도록 import도 try 안에서 한다.
        from app.notify.lotto_image import render_lotto645_check_image, render_win720_check_image

        if lottery_type == "lotto645":
            games = [game for line in (check.numbers or "").split("\n") for game in parse_lotto645_games(line.strip())]
            if not games:
                raise ValueError("파싱된 게임이 없습니다.")
            png = render_lotto645_check_image(games, check.winning)
        else:
            tickets = parse_win720_tickets(check.numbers)
            if not tickets:
                raise ValueError("파싱된 티켓이 없습니다.")
            png = render_win720_check_image(tickets, check.winning720)
    except Exception:
        logger.warning("당첨 확인 이미지 생성에 실패해 텍스트 embed로 대체합니다.", exc_info=True)
        return embed, None

    filename = f"{lottery_type}_{render_round}.png"
    embed["fields"] = [f for f in embed["fields"] if f["name"] not in ("당첨번호", "번호")]
    embed["image"] = {"url": f"attachment://{filename}"}
    return embed, [(filename, png, "image/png")]


def notify_check_result(check: CheckResult | None, lottery_type: str, round_no: int) -> None:
    """당첨 확인 결과를 디스코드 채널로 전송한다."""
    embed, files = _build_check_message(check, lottery_type, round_no)
    _send_embed(embed, files)
    logger.info("당첨 확인 알림 전송 완료 (type=%s, round=%s)", lottery_type, round_no)
