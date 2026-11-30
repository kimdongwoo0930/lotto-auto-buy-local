"""로또 공 이미지 렌더링 / 디스코드 첨부 전송 테스트 (네트워크 사용 없음)."""
from __future__ import annotations

import json
import sys
from datetime import datetime
from types import SimpleNamespace

import pytest

import app.notify.discord as discord
from app.notify import lotto_image
from app.notify.discord import _build_check_embed, _build_check_message, _send_embed
from app.purchase.types import PurchaseResult
from app.results import CheckResult, WinningNumbers

WINNING = WinningNumbers(round=1245, numbers=[4, 5, 25, 28, 32, 42], bonus=12, draw_date="20261010")
SAMPLE_TEXT = "[A] 자동: 5 12 21 40 41 45\n[B] 자동: 4 5 24 27 36 44\n[C] 자동: 13 25 28 39 43 44"


def _check(numbers: str = SAMPLE_TEXT, winning: WinningNumbers | None = WINNING, win_result: str = "낙첨") -> CheckResult:
    return CheckResult("로또6/45", "1245", numbers, win_result, "-", "2026-10-10", winning=winning)


def test_render_returns_png():
    try:
        lotto_image._load_font(20)
    except RuntimeError:
        pytest.skip("한글 폰트를 찾을 수 없는 환경")

    games = [("A", [5, 12, 21, 40, 41, 45]), ("B", [4, 5, 24, 27, 36, 44]), ("C", [13, 25, 28, 39, 43, 44])]
    png = lotto_image.render_lotto645_check_image(games, WINNING)
    assert png.startswith(b"\x89PNG")


def test_load_font_raises_without_font(monkeypatch):
    monkeypatch.setattr(lotto_image, "_FONT_CANDIDATES", [])
    monkeypatch.delenv("LOTTO_FONT_PATH", raising=False)
    with pytest.raises(RuntimeError):
        lotto_image._load_font(20)


def test_check_message_with_image(monkeypatch):
    monkeypatch.setattr(lotto_image, "render_lotto645_check_image", lambda games, winning: b"\x89PNGfake")
    embed, files = _build_check_message(_check(numbers=SAMPLE_TEXT + "\n[D] 자동: 4 5 25 1 2 3", win_result="당첨"), "lotto645", 1245)

    assert files == [("lotto645_1245.png", b"\x89PNGfake", "image/png")]
    assert embed["image"] == {"url": "attachment://lotto645_1245.png"}
    assert [f["name"] for f in embed["fields"]] == ["회차", "결과", "당첨금"]
    assert "5등" in embed["title"]  # 제목/색 로직은 그대로


def test_check_message_passes_parsed_games(monkeypatch):
    captured = {}

    def fake(games, winning):
        captured["games"] = games
        return b"\x89PNG"

    monkeypatch.setattr(lotto_image, "render_lotto645_check_image", fake)
    _build_check_message(_check(), "lotto645", 1245)
    assert [slot for slot, _ in captured["games"]] == ["A", "B", "C"]


def test_check_message_falls_back_on_render_error(monkeypatch):
    def boom(games, winning):
        raise RuntimeError("font missing")

    monkeypatch.setattr(lotto_image, "render_lotto645_check_image", boom)
    embed, files = _build_check_message(_check(), "lotto645", 1245)

    assert files is None
    assert embed == _build_check_embed(_check(), "lotto645", 1245)
    assert "image" not in embed
    assert [f["name"] for f in embed["fields"]] == ["회차", "결과", "당첨금", "당첨번호", "번호"]


def test_check_message_falls_back_on_import_error(monkeypatch):
    # Pillow가 없어서 lotto_image를 import할 수 없는 상황 (None이면 import 시 ImportError)
    monkeypatch.setitem(sys.modules, "app.notify.lotto_image", None)
    embed, files = _build_check_message(_check(), "lotto645", 1245)

    assert files is None
    assert embed == _build_check_embed(_check(), "lotto645", 1245)
    assert "image" not in embed


def test_check_message_without_winning_or_other_type(monkeypatch):
    def boom(games, winning):
        raise AssertionError("렌더링하면 안 됨")

    monkeypatch.setattr(lotto_image, "render_lotto645_check_image", boom)

    embed, files = _build_check_message(_check(winning=None), "lotto645", 1245)
    assert files is None and "image" not in embed

    check = CheckResult("연금복권720+", "300", "2:023750", "낙첨", "-", "2026-10-10", winning=WINNING)
    embed, files = _build_check_message(check, "win720", 300)
    assert files is None and "image" not in embed

    embed, files = _build_check_message(None, "lotto645", 1245)
    assert files is None


class _FakeResponse:
    def raise_for_status(self) -> None:
        pass


@pytest.fixture
def fake_post(monkeypatch):
    # settings는 frozen dataclass라 속성 대신 모듈의 settings 객체 자체를 바꾼다 (.env를 읽지 않음)
    monkeypatch.setattr(discord, "settings", SimpleNamespace(discord_token="tok", discord_channel_id="123"))
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return _FakeResponse()

    monkeypatch.setattr(discord.requests, "post", post)
    return calls


def test_send_embed_multipart(fake_post):
    embed = {"title": "t", "image": {"url": "attachment://a.png"}}
    _send_embed(embed, [("a.png", b"PNGDATA", "image/png")])

    (url, kwargs), = fake_post
    assert url.endswith("/channels/123/messages")
    assert kwargs["headers"] == {"Authorization": "Bot tok"}
    assert "json" not in kwargs
    payload = json.loads(kwargs["data"]["payload_json"])
    assert payload["embeds"][0]["title"] == "t"
    assert payload["embeds"][0]["footer"] == {"text": "lotto-auto-buy-local"}
    assert payload["attachments"] == [{"id": 0, "filename": "a.png"}]
    assert kwargs["files"] == {"files[0]": ("a.png", b"PNGDATA", "image/png")}


def test_send_embed_json_without_files(fake_post):
    _send_embed({"title": "t"})

    (url, kwargs), = fake_post
    assert kwargs["json"]["embeds"][0]["title"] == "t"
    assert "files" not in kwargs and "data" not in kwargs


def test_send_embed_skips_without_token(monkeypatch):
    monkeypatch.setattr(discord, "settings", SimpleNamespace(discord_token="", discord_channel_id="123"))
    monkeypatch.setattr(discord.requests, "post", lambda *a, **k: pytest.fail("전송하면 안 됨"))
    _send_embed({"title": "t"}, [("a.png", b"x", "image/png")])


# --- 구매 완료 알림 이미지 ---------------------------------------------------------

LOTTO_GAMES = [[5, 12, 21, 40, 41, 45], [4, 5, 24, 27, 36, 44], [13, 25, 28, 39, 43, 44]]
WIN720_TICKETS = [{"group": 2, "number": "023750"}, {"group": 4, "number": "023750"}]


def _need_font():
    try:
        lotto_image._load_font(20)
    except RuntimeError:
        pytest.skip("한글 폰트를 찾을 수 없는 환경")


def test_render_purchase_images_png():
    _need_font()
    assert lotto_image.render_lotto645_purchase_image(LOTTO_GAMES).startswith(b"\x89PNG")
    assert lotto_image.render_win720_purchase_image(WIN720_TICKETS).startswith(b"\x89PNG")


def test_render_purchase_images_reject_empty():
    _need_font()
    with pytest.raises(ValueError):
        lotto_image.render_lotto645_purchase_image([])
    with pytest.raises(ValueError):
        lotto_image.render_win720_purchase_image([])
    with pytest.raises(ValueError):
        lotto_image.render_win720_purchase_image([{"group": 1, "number": ""}])


def _purchase(type_: str = "lotto645", status: str = "success", round_no: int | None = 1245) -> PurchaseResult:
    numbers = LOTTO_GAMES if type_ == "lotto645" else WIN720_TICKETS
    return PurchaseResult(
        type=type_,
        round=round_no,
        numbers=numbers,
        amount=5000,
        bought_at=datetime(2026, 10, 7, 12, 0),
        status=status,
        message="" if status == "success" else "예치금 부족",
    )


@pytest.mark.parametrize(
    "type_, func_name",
    [("lotto645", "render_lotto645_purchase_image"), ("win720", "render_win720_purchase_image")],
)
def test_purchase_message_with_image(monkeypatch, type_, func_name):
    monkeypatch.setattr(lotto_image, func_name, lambda numbers: b"\x89PNGfake")
    embed, files = discord._build_purchase_message(_purchase(type_))

    assert files == [(f"{type_}_buy_1245.png", b"\x89PNGfake", "image/png")]
    assert embed["image"] == {"url": f"attachment://{type_}_buy_1245.png"}
    assert "번호" not in [f["name"] for f in embed["fields"]]
    assert [f["name"] for f in embed["fields"]] == ["회차", "금액"]


def test_purchase_message_round_none_uses_x(monkeypatch):
    monkeypatch.setattr(lotto_image, "render_win720_purchase_image", lambda numbers: b"\x89PNG")
    _, files = discord._build_purchase_message(_purchase("win720", round_no=None))
    assert files[0][0] == "win720_buy_x.png"


@pytest.mark.parametrize(
    "type_, func_name",
    [("lotto645", "render_lotto645_purchase_image"), ("win720", "render_win720_purchase_image")],
)
def test_purchase_message_falls_back_on_render_error(monkeypatch, type_, func_name):
    def boom(numbers):
        raise RuntimeError("font missing")

    monkeypatch.setattr(lotto_image, func_name, boom)
    embed, files = discord._build_purchase_message(_purchase(type_))

    assert files is None
    assert embed == discord._build_purchase_embed(_purchase(type_))
    assert "번호" in [f["name"] for f in embed["fields"]]
    assert "image" not in embed


def test_purchase_message_falls_back_on_import_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "app.notify.lotto_image", None)
    embed, files = discord._build_purchase_message(_purchase("lotto645"))
    assert files is None and "image" not in embed


@pytest.mark.parametrize("type_", ["lotto645", "win720"])
def test_purchase_message_fail_status_is_text_only(monkeypatch, type_):
    def boom(numbers):
        raise AssertionError("렌더링하면 안 됨")

    monkeypatch.setattr(lotto_image, "render_lotto645_purchase_image", boom)
    monkeypatch.setattr(lotto_image, "render_win720_purchase_image", boom)
    result = _purchase(type_, status="fail")
    embed, files = discord._build_purchase_message(result)

    assert files is None
    assert embed == discord._build_purchase_embed(result)
    assert "image" not in embed
