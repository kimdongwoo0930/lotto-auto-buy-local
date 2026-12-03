"""연금복권 720+ 당첨 확인 테스트 (네트워크 사용 없음)."""
from __future__ import annotations

import pytest

import app.notify.discord as discord
import app.results as results
from app.notify import lotto_image
from app.notify.discord import _COLOR_LOSE, _COLOR_SUCCESS, _build_check_embed, _build_check_message
from app.results import CheckResult, Win720WinningNumbers, parse_win720_tickets, win720_rank

WINNING720 = Win720WinningNumbers(round=344, group=2, number="980317", bonus="023986", draw_date="20261203")

# 실제 344회 구매내역: 티켓 한 장이 한 행이다
ROW_344_A = {
    "구입일자": "2026-12-02", "복권명": "연금복권720+", "회차": "344", "선택번호/복권번호": "2:633888",
    "구입매수": "1", "당첨결과": "낙첨", "당첨금": "-", "추첨일": "2026-12-03",
}
ROW_344_B = {**ROW_344_A, "선택번호/복권번호": "3:633888"}
ROW_LOTTO = {**ROW_344_A, "복권명": "로또6/45", "선택번호/복권번호": "[A] 자동: 1 2 3 4 5 6"}
ROW_OTHER_ROUND = {**ROW_344_A, "회차": "343", "선택번호/복권번호": "1:111111"}


def _check720(numbers: str = "2:633888\n3:633888", win_result: str = "낙첨", winning720=WINNING720) -> CheckResult:
    return CheckResult("연금복권720+", "344", numbers, win_result, "-", "2026-12-03", winning720=winning720)


def _fields(embed: dict) -> dict[str, str]:
    return {f["name"]: f["value"] for f in embed["fields"]}


# --- _find_result 집계 -------------------------------------------------------------

def test_find_result_aggregates_all_tickets(monkeypatch):
    monkeypatch.setattr(results, "_fetch_recent_purchases", lambda: [ROW_LOTTO, ROW_344_A, ROW_OTHER_ROUND, ROW_344_B])
    check = results._find_result(344, "연금복권")

    assert check.numbers == "2:633888\n3:633888"
    assert check.win_result == "낙첨"
    assert check.prize == "-"
    assert check.round == "344"
    assert check.draw_date == "2026-12-03"


def test_find_result_mixed_win_and_lose(monkeypatch):
    won = {**ROW_344_A, "당첨결과": "당첨", "당첨금": "1,000원"}
    monkeypatch.setattr(results, "_fetch_recent_purchases", lambda: [ROW_344_B, won])
    check = results._find_result(344, "연금복권")
    assert (check.win_result, check.prize) == ("당첨", "1,000원")


def test_find_result_sums_prizes(monkeypatch):
    rows = [
        {**ROW_344_A, "당첨결과": "당첨", "당첨금": "5,000원"},
        {**ROW_344_B, "당첨결과": "당첨", "당첨금": "1,000원"},
    ]
    monkeypatch.setattr(results, "_fetch_recent_purchases", lambda: rows)
    assert results._find_result(344, "연금복권").prize == "6,000원"


def test_find_result_pending_and_missing(monkeypatch):
    pending = {**ROW_344_A, "당첨결과": "미추첨"}
    monkeypatch.setattr(results, "_fetch_recent_purchases", lambda: [ROW_344_B, pending])
    assert results._find_result(344, "연금복권").win_result == "미추첨"

    monkeypatch.setattr(results, "_fetch_recent_purchases", lambda: [ROW_OTHER_ROUND])
    assert results._find_result(344, "연금복권") is None


# --- 당첨번호 조회 -----------------------------------------------------------------

def _api_json() -> dict:
    def entries(rnd, group, number, bonus):
        return [
            {"psltEpsd": rnd, "wnSqNo": 1, "wnBndNo": str(group), "wnRnkVl": number, "psltRflYmd": "20261203"},
            {"psltEpsd": rnd, "wnSqNo": 2, "wnBndNo": "0", "wnRnkVl": number[1:]},
            {"psltEpsd": rnd, "wnSqNo": 21, "wnBndNo": "0", "wnRnkVl": bonus},
        ]

    return {"data": {"result": entries(343, 1, "574169", "152448") + entries(344, 2, "980317", "023986")}}


class _Resp:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self) -> None:
        pass

    def json(self):
        return self._payload


def test_fetch_win720_winning_numbers(monkeypatch):
    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return _Resp(_api_json())

    monkeypatch.setattr(results.requests, "get", fake_get)
    winning = results.fetch_win720_winning_numbers(344)

    assert winning == Win720WinningNumbers(344, 2, "980317", "023986", "20261203")  # 보너스 앞자리 0 유지
    assert calls[0][1]["params"] == {"srchPsltEpsd": 344}
    assert calls[0][1]["headers"]["Referer"].endswith("/pt720/result")
    assert results.fetch_win720_winning_numbers(343).number == "574169"


def test_fetch_win720_missing_round_and_errors(monkeypatch):
    monkeypatch.setattr(results.requests, "get", lambda *a, **k: _Resp(_api_json()))
    assert results.fetch_win720_winning_numbers(999) is None

    def boom(*a, **k):
        raise ConnectionError("down")

    monkeypatch.setattr(results.requests, "get", boom)
    assert results.fetch_win720_winning_numbers(344) is None


# --- 등수 판정 ---------------------------------------------------------------------

@pytest.mark.parametrize(
    "group, number, label, trailing",
    [
        (2, "980317", "1등", 6),
        (4, "980317", "2등", 6),
        (1, "023986", "보너스", None),
        (3, "080317", "3등", 5),
        (3, "000317", "4등", 4),
        (5, "112317", "5등", 3),
        (1, "111117", "6등", 2),
        (1, "111127", "7등", 1),
        (2, "633888", None, 0),
    ],
)
def test_win720_rank(group, number, label, trailing):
    rank = win720_rank(group, number, WINNING720)
    assert rank.label == label
    if trailing is not None:
        assert rank.trailing == trailing
    assert (rank.order is None) == (label is None)
    assert rank.bonus == (label == "보너스")


def test_win720_rank_order():
    labels = ["1등", "2등", "보너스", "3등", "4등", "5등", "6등", "7등"]
    cases = [(2, "980317"), (4, "980317"), (1, "023986"), (3, "080317"), (3, "000317"), (5, "112317"), (1, "111117"), (1, "111127")]
    orders = [win720_rank(g, n, WINNING720).order for g, n in cases]
    assert orders == sorted(orders) and len(set(orders)) == len(labels)


def test_parse_win720_tickets():
    assert parse_win720_tickets("2:633888\n이상한 줄\n3:023750") == [(2, "633888"), (3, "023750")]
    assert parse_win720_tickets("") == []


# --- embed / message ---------------------------------------------------------------

def test_check_embed_real_344_lists_both_tickets():
    embed = _build_check_embed(_check720(), "win720", 344)
    fields = _fields(embed)

    assert "🎉" not in embed["title"]
    assert embed["color"] == _COLOR_LOSE
    assert fields["당첨번호"] == "`2조` 980317 · 보너스 023986"
    assert fields["번호"].split("\n") == ["`2조` 633888 → 낙첨", "`3조` 633888 → 낙첨"]


def test_check_embed_demo_ranks():
    numbers = "2:980317\n4:980317\n1:023986\n5:112317\n3:633888"
    embed = _build_check_embed(_check720(numbers, "당첨"), "win720", 344)
    lines = _fields(embed)["번호"].split("\n")

    assert "1등" in embed["title"] and "🎉" in embed["title"]
    assert embed["color"] == _COLOR_SUCCESS
    assert lines[0] == "`2조` **980317** → 🎉 **1등** (조+6자리 일치)"
    assert lines[1] == "`4조` **980317** → 🎉 **2등** (6자리 일치)"
    assert lines[2] == "`1조` **023986** → 🎉 **보너스** (보너스 일치)"
    assert lines[3] == "`5조` 112**317** → 🎉 **5등** (끝 3자리 일치)"
    assert lines[4] == "`3조` 633888 → 낙첨"


def test_check_embed_without_winning720_lists_all_tickets():
    embed = _build_check_embed(_check720(winning720=None), "win720", 344)
    assert [f["name"] for f in embed["fields"]] == ["회차", "결과", "당첨금", "번호"]
    assert _fields(embed)["번호"].split("\n") == ["`2조` 633888", "`3조` 633888"]


def test_check_message_with_image(monkeypatch):
    monkeypatch.setattr(lotto_image, "render_win720_check_image", lambda tickets, winning: b"\x89PNGfake")
    embed, files = _build_check_message(_check720("2:980317\n3:633888", "당첨"), "win720", 344)

    assert files == [("win720_344.png", b"\x89PNGfake", "image/png")]
    assert embed["image"] == {"url": "attachment://win720_344.png"}
    assert [f["name"] for f in embed["fields"]] == ["회차", "결과", "당첨금"]
    assert "1등" in embed["title"]


def test_check_message_passes_parsed_tickets(monkeypatch):
    captured = {}

    def fake(tickets, winning):
        captured["args"] = (tickets, winning)
        return b"\x89PNG"

    monkeypatch.setattr(lotto_image, "render_win720_check_image", fake)
    _build_check_message(_check720(), "win720", 344)
    assert captured["args"] == ([(2, "633888"), (3, "633888")], WINNING720)


def test_check_message_falls_back_on_render_error(monkeypatch):
    def boom(tickets, winning):
        raise RuntimeError("font missing")

    monkeypatch.setattr(lotto_image, "render_win720_check_image", boom)
    embed, files = _build_check_message(_check720(), "win720", 344)

    assert files is None
    assert embed == _build_check_embed(_check720(), "win720", 344)
    assert "image" not in embed


def test_check_message_without_winning720_is_text_only():
    embed, files = _build_check_message(_check720(winning720=None), "win720", 344)
    assert files is None and "image" not in embed


def test_render_win720_check_image_png():
    try:
        lotto_image._load_font(20)
    except RuntimeError:
        pytest.skip("한글 폰트를 찾을 수 없는 환경")

    tickets = [(2, "633888"), (3, "633888")]
    assert lotto_image.render_win720_check_image(tickets, WINNING720).startswith(b"\x89PNG")
    with pytest.raises(ValueError):
        lotto_image.render_win720_check_image([], WINNING720)
