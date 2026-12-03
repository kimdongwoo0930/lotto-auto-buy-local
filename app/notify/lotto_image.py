"""로또 6/45 당첨 확인 결과를 로또 공 이미지(PNG)로 그린다.

디스코드 마크다운은 글자 색을 못 바꾸기 때문에, 일치한 번호를 색으로 보여주려고
두 가지 색(일치/불일치)만 쓰는 공 카드 이미지를 만들어 embed에 첨부한다.
구매 완료 알림에는 당첨 여부가 없으므로 중립색(PICK)의 공 카드 이미지를 쓴다.

- 당첨번호 6개 + 보너스는 MATCH 색으로 표시한다(보너스 공에는 흰색 테두리).
- 각 게임에서 당첨번호와 일치한 공은 MATCH, 나머지는 MISS 색으로 칠한다.
- 2등(5개+보너스)인 게임에서만 보너스 공을 MATCH 색 + 흰색 테두리로 표시한다.

렌더링 도중 문제(폰트 없음 등)가 생기면 예외를 그대로 던진다. 폴백(텍스트 embed)은
호출하는 쪽(discord.py)에서 처리한다.
"""
from __future__ import annotations

import io
import os

from PIL import Image, ImageDraw, ImageFont

from app.results import (
    WinningNumbers,
    Win720WinningNumbers,
    lotto645_rank,
    win720_rank,
    win720_rank_detail,
)

# --- 렌더링 배율 -----------------------------------------------------------
# 논리 좌표(logical px)로 레이아웃을 잡고, 3배 크게 그린 뒤 LANCZOS로 줄여서
# 최종 2배 밀도(retina) 이미지를 만든다. (그리는 배율 = 최종 배율 x 3)
_OUT_SCALE = 2
_SS = 3  # 슈퍼샘플링 배수
_DRAW_SCALE = _OUT_SCALE * _SS

# --- 색상 (디스코드 다크 테마) --------------------------------------------------
_BG = (0x2B, 0x2D, 0x31)
_TEXT = (0xF2, 0xF3, 0xF5)
_MUTED = (0x94, 0x9B, 0xA4)
_SLOT_BG = (0x1E, 0x1F, 0x22)
_DIVIDER = (0x3F, 0x41, 0x47)
_WHITE = (0xFF, 0xFF, 0xFF)

# 공 색상: 일치(MATCH) / 불일치(MISS) 두 가지뿐. 나중에 바꾸기 쉽도록 상수로 모아둔다.
MATCH_FILL = (0xFB, 0xC4, 0x00)  # 금색
MATCH_TEXT = (0x1E, 0x1F, 0x22)
MISS_FILL = (0x3A, 0x3C, 0x42)
MISS_TEXT = (0x80, 0x84, 0x8E)
# 구매 완료 이미지용 중립색 (금색은 "일치"를 뜻하므로 쓰지 않는다)
PICK_FILL = (0xE3, 0xE5, 0xE8)
PICK_TEXT = (0x1E, 0x1F, 0x22)

# --- 레이아웃 (논리 px) --------------------------------------------------------
_WIDTH = 620
_PAD_X = 28
_PAD_TOP = 22
_PAD_BOTTOM = 22
_BALL_D = 44
_BALL_GAP = 10
_LABEL_W = 78  # 왼쪽 라벨("당첨번호" / 슬롯) 영역 폭
_HEADER_H = _BALL_D + 12
_DIVIDER_GAP = 14
_ROW_H = 62
_SLOT_SIZE = 30
_BADGE_CX = _WIDTH - _PAD_X - 52  # 오른쪽 결과 배지의 가운데 x
_SLOT_X = _PAD_X + 4  # 확인 이미지의 슬롯 라벨 왼쪽 x
# 구매 이미지: 헤더/배지 없이 내용 폭에 맞춘다
_BUY_PAD_Y = 14
_BUY_LABEL_GAP = 16  # 라벨과 첫 공 사이

# --- 폰트 -----------------------------------------------------------------------
_FONT_ENV = "LOTTO_FONT_PATH"
_FONT_CANDIDATES: list[tuple[str, int]] = [
    ("/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf", 0),  # Debian fonts-nanum
    ("/usr/share/fonts/truetype/nanum/NanumGothic.ttf", 0),
    ("/System/Library/Fonts/AppleSDGothicNeo.ttc", 6),  # macOS (index 6 = Bold)
    ("/System/Library/Fonts/Supplemental/AppleGothic.ttf", 0),
]


def _load_font(size: int) -> ImageFont.FreeTypeFont:
    """한글이 나오는 폰트를 찾아 불러온다. 없으면 예외 (기본 폰트는 한글이 깨지므로 쓰지 않는다)."""
    candidates: list[tuple[str, int]] = list(_FONT_CANDIDATES)
    env_path = os.environ.get(_FONT_ENV)
    if env_path:
        candidates.insert(0, (env_path, 0))

    for path, index in candidates:
        if not os.path.exists(path):
            continue
        try:
            return ImageFont.truetype(path, size, index=index)
        except OSError:
            continue
    raise RuntimeError(
        f"한글 폰트를 찾지 못했습니다. fonts-nanum을 설치하거나 {_FONT_ENV}로 폰트 경로를 지정하세요."
    )


class _Painter:
    """논리 좌표를 받아 확대된 캔버스에 그리는 작은 헬퍼."""

    def __init__(self, width: int, height: int) -> None:
        self.s = _DRAW_SCALE
        self.img = Image.new("RGBA", (width * self.s, height * self.s), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.img)
        self._fonts: dict[int, ImageFont.FreeTypeFont] = {}

    def font(self, size: float) -> ImageFont.FreeTypeFont:
        px = round(size * self.s)
        if px not in self._fonts:
            self._fonts[px] = _load_font(px)
        return self._fonts[px]

    def _box(self, x0: float, y0: float, x1: float, y1: float) -> tuple[float, float, float, float]:
        s = self.s
        return (x0 * s, y0 * s, x1 * s - 1, y1 * s - 1)

    def rounded(self, x0, y0, x1, y1, radius, fill) -> None:
        self.d.rounded_rectangle(self._box(x0, y0, x1, y1), radius=radius * self.s, fill=fill)

    def circle(self, cx, cy, r, fill=None, outline=None, width=0) -> None:
        self.d.ellipse(
            self._box(cx - r, cy - r, cx + r, cy + r),
            fill=fill,
            outline=outline,
            width=round(width * self.s),
        )

    def line(self, x0, y0, x1, y1, fill, width=1) -> None:
        s = self.s
        self.d.line((x0 * s, y0 * s, x1 * s, y1 * s), fill=fill, width=round(width * s))

    def text(self, x, y, text, size, fill, anchor="mm", stroke=0.0, stroke_fill=None) -> None:
        s = self.s
        self.d.text(
            (x * s, y * s),
            text,
            font=self.font(size),
            fill=fill,
            anchor=anchor,
            stroke_width=round(stroke * s),
            stroke_fill=stroke_fill,
        )


def _draw_ball(p: _Painter, cx: float, cy: float, label: str, fill, text_color, *, ring: bool = False) -> None:
    """공 하나. ring이면 흰색 테두리(보너스 일치 표시)."""
    r = _BALL_D / 2
    if ring:
        p.circle(cx, cy, r + 3.5, outline=_WHITE, width=2)
    p.circle(cx, cy, r, fill=fill)
    p.text(cx, cy - 1.0, label, 20, text_color)


def _draw_check_ball(p: _Painter, cx: float, cy: float, n: int, *, lit: bool, ring: bool = False) -> None:
    """당첨 확인용 공. lit이면 MATCH 색, 아니면 MISS 색."""
    if lit:
        _draw_ball(p, cx, cy, str(n), MATCH_FILL, MATCH_TEXT, ring=ring)
    else:
        _draw_ball(p, cx, cy, str(n), MISS_FILL, MISS_TEXT)


def _draw_label(p: _Painter, x0: float, cy: float, text: str, width: float = _SLOT_SIZE) -> None:
    """슬롯/조 라벨 (디스코드 인라인 코드 느낌의 어두운 둥근 사각형)."""
    p.rounded(x0, cy - _SLOT_SIZE / 2, x0 + width, cy + _SLOT_SIZE / 2, 7, _SLOT_BG)
    p.text(x0 + width / 2, cy - 0.5, text, 16, _TEXT)


def _draw_badge(p: _Painter, cy: float, label: str | None, detail: str, cx: float = _BADGE_CX) -> None:
    """오른쪽 결과 배지. label이 있으면 MATCH 색 알약 + 설명, 없으면 muted "낙첨" + 설명."""
    if label is None:
        p.text(cx, cy - 9, "낙첨", 17, _MUTED)
        p.text(cx, cy + 12, detail, 13, _MUTED)
        return

    pill_w, pill_h = max(62, _text_width(p, label, 16) + 24), 28
    x0 = cx - pill_w / 2
    y0 = cy - 9 - pill_h / 2
    p.rounded(x0, y0, x0 + pill_w, y0 + pill_h, pill_h / 2, MATCH_FILL)
    p.text(cx, cy - 9, label, 16, MATCH_TEXT)
    p.text(cx, cy + 18, detail, 13, _MUTED)


def _text_width(p: _Painter, text: str, size: float) -> float:
    """논리 px 단위의 글자 폭."""
    return p.font(size).getlength(text) / p.s


def _draw_result_badge(p: _Painter, cy: float, rank: int | None, match_count: int) -> None:
    if rank is None:
        _draw_badge(p, cy, None, f"{match_count}개 일치")
        return
    _draw_badge(p, cy, f"{rank}등", "5개+보너스" if rank == 2 else f"{match_count}개 일치")


def render_lotto645_check_image(games: list[tuple[str, list[int]]], winning: WinningNumbers) -> bytes:
    """당첨번호와 게임별 공 이미지를 그려 PNG 바이트로 반환한다. 문제가 생기면 예외를 던진다."""
    height = _PAD_TOP + _HEADER_H + _DIVIDER_GAP + len(games) * _ROW_H + _PAD_BOTTOM
    if not games:
        height = _PAD_TOP + _HEADER_H + _PAD_BOTTOM
    p = _Painter(_WIDTH, height)

    # 카드 배경 (둥근 모서리)
    p.rounded(0, 0, _WIDTH, height, 14, _BG)

    ball_x0 = _PAD_X + _LABEL_W + _BALL_D / 2  # 첫 번째 공의 중심 x
    pitch = _BALL_D + _BALL_GAP

    # 상단: 당첨번호 6개 + "+" + 보너스
    cy = _PAD_TOP + _HEADER_H / 2
    p.text(_PAD_X, cy, "당첨번호", 16, _MUTED, anchor="lm")
    for i, n in enumerate(winning.numbers):
        _draw_check_ball(p, ball_x0 + i * pitch, cy, n, lit=True)
    plus_x = ball_x0 + 5 * pitch + _BALL_D / 2 + 17
    p.text(plus_x, cy, "+", 24, _MUTED)
    _draw_check_ball(p, plus_x + 17 + _BALL_D / 2, cy, winning.bonus, lit=True, ring=True)

    if not games:
        return _finish(p)

    # 구분선
    div_y = _PAD_TOP + _HEADER_H + _DIVIDER_GAP / 2
    p.line(_PAD_X, div_y, _WIDTH - _PAD_X, div_y, _DIVIDER, width=1)

    # 게임별 행
    row_top = _PAD_TOP + _HEADER_H + _DIVIDER_GAP
    for idx, (slot, game) in enumerate(games):
        cy = row_top + idx * _ROW_H + _ROW_H / 2
        rank, match_count, _ = lotto645_rank(game, winning)

        _draw_label(p, _SLOT_X, cy, slot)

        for i, n in enumerate(game):
            is_win = n in winning.numbers
            is_bonus_ring = rank == 2 and n == winning.bonus
            _draw_check_ball(p, ball_x0 + i * pitch, cy, n, lit=is_win or is_bonus_ring, ring=is_bonus_ring)

        _draw_result_badge(p, cy, rank, match_count)

    return _finish(p)


# 연금복권 당첨 확인 이미지: 라벨(당첨번호/보너스) | 조 | 공 6개 | 배지
_W720_GROUP_W = 52  # 조 칸(알약/라벨) 폭
_W720_WIDTH = 640
_W720_BADGE_CX = _W720_WIDTH - _PAD_X - 58
_W720_HEADER_PITCH = _ROW_H  # 당첨번호/보너스 두 행의 간격 (보너스 테두리가 닿지 않도록)
_W720_BALL_X0 = _PAD_X + _LABEL_W + _W720_GROUP_W + 14 + _BALL_D / 2  # 첫 번째 공의 중심 x


def _draw_pill(p: _Painter, x0: float, cy: float, text: str, width: float) -> None:
    """MATCH 색 알약 (조 표시용)."""
    h = _SLOT_SIZE
    p.rounded(x0, cy - h / 2, x0 + width, cy + h / 2, h / 2, MATCH_FILL)
    p.text(x0 + width / 2, cy - 0.5, text, 16, MATCH_TEXT)


def render_win720_check_image(tickets: list[tuple[int, str]], winning: Win720WinningNumbers) -> bytes:
    """연금복권 720+ 당첨번호와 티켓별 결과를 공 이미지로 그려 PNG 바이트로 반환한다. 문제가 생기면 예외를 던진다."""
    if not tickets:
        raise ValueError("그릴 티켓이 없습니다.")
    for _, number in tickets:
        if len(number) != 6 or not number.isdigit():
            raise ValueError(f"연금복권 번호 형식 오류: {number!r}")

    tickets = sorted(tickets, key=lambda t: t[0])
    header_bottom = _PAD_TOP + _HEADER_H + _W720_HEADER_PITCH
    height = header_bottom + _DIVIDER_GAP + len(tickets) * _ROW_H + _PAD_BOTTOM
    p = _Painter(_W720_WIDTH, height)
    p.rounded(0, 0, _W720_WIDTH, height, 14, _BG)

    pitch = _BALL_D + _BALL_GAP
    group_x0 = _PAD_X + _LABEL_W

    # 상단 1행: 당첨번호 = 1등 조 + 6자리
    cy = _PAD_TOP + _HEADER_H / 2
    p.text(_PAD_X, cy, "당첨번호", 16, _MUTED, anchor="lm")
    _draw_pill(p, group_x0, cy, f"{winning.group}조", _W720_GROUP_W)
    for i, ch in enumerate(winning.number):
        _draw_ball(p, _W720_BALL_X0 + i * pitch, cy, ch, MATCH_FILL, MATCH_TEXT)

    # 상단 2행: 보너스 = 조 무관(각조) + 6자리 (흰색 테두리)
    cy = _PAD_TOP + _HEADER_H / 2 + _W720_HEADER_PITCH
    p.text(_PAD_X, cy, "보너스", 16, _MUTED, anchor="lm")
    _draw_pill(p, group_x0, cy, "각조", _W720_GROUP_W)
    for i, ch in enumerate(winning.bonus):
        _draw_ball(p, _W720_BALL_X0 + i * pitch, cy, ch, MATCH_FILL, MATCH_TEXT, ring=True)

    # 구분선
    div_y = header_bottom + _DIVIDER_GAP / 2
    p.line(_PAD_X, div_y, _W720_WIDTH - _PAD_X, div_y, _DIVIDER, width=1)

    # 티켓별 행
    row_top = header_bottom + _DIVIDER_GAP
    for idx, (group, number) in enumerate(tickets):
        cy = row_top + idx * _ROW_H + _ROW_H / 2
        rank = win720_rank(group, number, winning)
        if idx == 0:
            p.text(_PAD_X, cy, "내 번호", 16, _MUTED, anchor="lm")

        # 조는 1등일 때만 의미가 있으므로 그때만 MATCH 알약, 아니면 일반 라벨
        if rank.label == "1등":
            _draw_pill(p, group_x0, cy, f"{group}조", _W720_GROUP_W)
        else:
            _draw_label(p, group_x0, cy, f"{group}조", _W720_GROUP_W)

        all_lit = rank.label in ("1등", "2등", "보너스")
        for i, ch in enumerate(number):
            x = _W720_BALL_X0 + i * pitch
            if all_lit:
                _draw_ball(p, x, cy, ch, MATCH_FILL, MATCH_TEXT, ring=rank.bonus and rank.label == "보너스")
            elif i >= len(number) - rank.trailing:
                _draw_ball(p, x, cy, ch, MATCH_FILL, MATCH_TEXT)
            else:
                _draw_ball(p, x, cy, ch, MISS_FILL, MISS_TEXT)

        _draw_badge(p, cy, rank.label, win720_rank_detail(rank), _W720_BADGE_CX)

    return _finish(p)


def _render_purchase_rows(rows: list[tuple[str, list[str]]], label_w: float) -> bytes:
    """(라벨, 공 글자 목록) 행들을 PICK 스타일 공 카드로 그린다. 폭은 내용에 맞춘다."""
    if not rows or any(not balls for _, balls in rows):
        raise ValueError("그릴 번호가 없습니다.")

    pitch = _BALL_D + _BALL_GAP
    max_balls = max(len(balls) for _, balls in rows)
    ball_x0 = _PAD_X + label_w + _BUY_LABEL_GAP + _BALL_D / 2
    width = round(ball_x0 - _BALL_D / 2 + max_balls * pitch - _BALL_GAP + _PAD_X)
    height = _BUY_PAD_Y * 2 + len(rows) * _ROW_H
    p = _Painter(width, height)
    p.rounded(0, 0, width, height, 14, _BG)

    for idx, (label, balls) in enumerate(rows):
        cy = _BUY_PAD_Y + idx * _ROW_H + _ROW_H / 2
        _draw_label(p, _PAD_X, cy, label, label_w)
        for i, text in enumerate(balls):
            _draw_ball(p, ball_x0 + i * pitch, cy, text, PICK_FILL, PICK_TEXT)

    return _finish(p)


def render_lotto645_purchase_image(games: list[list[int]]) -> bytes:
    """구매한 로또 6/45 게임들을 공 이미지로 그려 PNG 바이트로 반환한다. 문제가 생기면 예외를 던진다."""
    rows = [(chr(ord("A") + i), [str(int(n)) for n in game]) for i, game in enumerate(games)]
    if len(rows) > 5:
        raise ValueError("로또 6/45는 한 번에 최대 5게임입니다.")
    return _render_purchase_rows(rows, _SLOT_SIZE)


def render_win720_purchase_image(tickets: list[dict]) -> bytes:
    """구매한 연금복권 720+ 번호를 (조 + 숫자 6칸) 공 이미지로 그려 PNG 바이트로 반환한다."""
    rows = []
    for t in tickets:
        number = str(t["number"])
        if not number.isdigit():
            raise ValueError(f"연금복권 번호 형식 오류: {number!r}")
        rows.append((f"{int(t['group'])}조", list(number)))  # 앞자리 0 유지를 위해 문자열 그대로 한 글자씩
    return _render_purchase_rows(rows, 46)


def _finish(p: _Painter) -> bytes:
    """확대된 캔버스를 최종 밀도로 줄여 PNG로 인코딩한다."""
    out_size = (p.img.width // _SS, p.img.height // _SS)
    final = p.img.resize(out_size, Image.LANCZOS)
    buf = io.BytesIO()
    final.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
