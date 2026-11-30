"""로또 6/45 게임별 등수/일치번호 표시 테스트 (네트워크 사용 없음)."""
from __future__ import annotations

import pytest

from app.notify.discord import _COLOR_LOSE, _COLOR_SUCCESS, _build_check_embed
from app.results import (
    CheckResult,
    WinningNumbers,
    lotto645_rank,
    parse_lotto645_games,
)

WINNING = WinningNumbers(round=1245, numbers=[4, 5, 25, 28, 32, 42], bonus=12, draw_date="20261010")

SAMPLE_TEXT = "[A] 자동: 5 12 21 40 41 45\n[B] 자동: 4 5 24 27 36 44\n[C] 자동: 13 25 28 39 43 44"


def _check(numbers: str = SAMPLE_TEXT, winning: WinningNumbers | None = WINNING, win_result: str = "낙첨") -> CheckResult:
    return CheckResult(
        lottery_name="로또6/45",
        round="1245",
        numbers=numbers,
        win_result=win_result,
        prize="-",
        draw_date="2026-10-10",
        winning=winning,
    )


def _fields(embed: dict) -> dict[str, str]:
    return {f["name"]: f["value"] for f in embed["fields"]}


@pytest.mark.parametrize(
    "game, expected",
    [
        ([4, 5, 25, 28, 32, 42], (1, 6, False)),
        ([4, 5, 25, 28, 32, 12], (2, 5, True)),  # 5개 + 보너스
        ([4, 5, 25, 28, 32, 45], (3, 5, False)),  # 5개, 보너스 불일치
        ([4, 5, 25, 28, 40, 45], (4, 4, False)),
        ([4, 5, 25, 12, 40, 45], (5, 3, True)),  # 3개 + 보너스는 그냥 5등
        ([4, 5, 20, 21, 40, 45], (None, 2, False)),
    ],
)
def test_lotto645_rank(game, expected):
    assert lotto645_rank(game, WINNING) == expected


def test_parse_lotto645_games():
    text = SAMPLE_TEXT + "\n[D] 수동: 1 2 3 4 5 6\n[E] 반자동: 7 8 9 10 11 12\n이상한 줄"
    assert parse_lotto645_games(text) == [
        ("A", [5, 12, 21, 40, 41, 45]),
        ("B", [4, 5, 24, 27, 36, 44]),
        ("C", [13, 25, 28, 39, 43, 44]),
        ("D", [1, 2, 3, 4, 5, 6]),
        ("E", [7, 8, 9, 10, 11, 12]),
    ]


def test_parse_lotto645_games_empty():
    assert parse_lotto645_games("") == []


def test_check_embed_round_1245_all_losing():
    embed = _build_check_embed(_check(), "lotto645", 1245)
    fields = _fields(embed)

    assert "🎉" not in embed["title"]
    assert embed["color"] == _COLOR_LOSE
    assert [f["name"] for f in embed["fields"]] == ["회차", "결과", "당첨금", "당첨번호", "번호"]
    assert fields["당첨번호"] == "04 · 05 · 25 · 28 · 32 · 42 + 보너스 12"

    line_a, line_b, line_c = fields["번호"].split("\n")
    # A: 05만 일치. 12는 보너스지만 2등이 아니므로 밑줄 없음
    assert line_a == "`A` **05** · 12 · 21 · 40 · 41 · 45 → 낙첨 (1개 일치)"
    assert line_b == "`B` **04** · **05** · 24 · 27 · 36 · 44 → 낙첨 (2개 일치)"
    assert line_c == "`C` 13 · **25** · **28** · 39 · 43 · 44 → 낙첨 (2개 일치)"
    assert "__" not in fields["번호"]


def test_check_embed_5th_rank():
    numbers = SAMPLE_TEXT + "\n[D] 자동: 4 5 25 1 2 3"
    embed = _build_check_embed(_check(numbers=numbers, win_result="당첨"), "lotto645", 1245)

    assert "5등" in embed["title"]
    assert "🎉" in embed["title"]
    assert embed["color"] == _COLOR_SUCCESS
    line_d = _fields(embed)["번호"].split("\n")[-1]
    assert line_d == "`D` **04** · **05** · **25** · 01 · 02 · 03 → 🎉 **5등** (3개 일치)"


def test_check_embed_2nd_rank_underlines_bonus():
    numbers = "[A] 자동: 4 5 25 28 32 12"
    embed = _build_check_embed(_check(numbers=numbers, win_result="당첨"), "lotto645", 1245)

    assert "2등" in embed["title"]
    assert _fields(embed)["번호"] == "`A` **04** · **05** · **25** · **28** · **32** · __12__ → 🎉 **2등** (5개+보너스)"


def test_check_embed_best_rank_in_title():
    numbers = "[A] 자동: 4 5 25 1 2 3\n[B] 자동: 4 5 25 28 1 2"
    embed = _build_check_embed(_check(numbers=numbers, win_result="당첨"), "lotto645", 1245)
    assert "4등" in embed["title"]


def test_check_embed_without_winning_falls_back():
    embed = _build_check_embed(_check(winning=None), "lotto645", 1245)
    fields = _fields(embed)

    assert "당첨번호" not in fields
    assert "**" not in fields["번호"]
    assert fields["번호"].split("\n")[0] == "`A` 05 · 12 · 21 · 40 · 41 · 45"
    assert embed["title"].endswith("당첨 확인")


def test_check_embed_unparseable_line_kept_raw():
    embed = _build_check_embed(_check(numbers="[A] 자동: 5 12 21 40 41 45\n알 수 없는 형식"), "lotto645", 1245)
    assert _fields(embed)["번호"].split("\n")[-1] == "알 수 없는 형식"


def test_check_embed_field_values_valid():
    embed = _build_check_embed(_check(numbers="", win_result="낙첨"), "lotto645", 1245)
    for f in embed["fields"]:
        assert 0 < len(f["value"]) <= 1024
    assert _fields(embed)["번호"] == "-"

    long_text = "\n".join(["[A] 자동: 1 2 3 4 5 6"] * 100)
    embed = _build_check_embed(_check(numbers=long_text), "lotto645", 1245)
    assert len(_fields(embed)["번호"]) <= 1024


def test_win720_unchanged():
    check = CheckResult("연금복권720+", "300", "2:023750", "낙첨", "-", "2026-10-10", winning=WINNING)
    embed = _build_check_embed(check, "win720", 300)
    assert [f["name"] for f in embed["fields"]] == ["회차", "결과", "당첨금", "번호"]
    assert _fields(embed)["번호"] == "`2조` 023750"
