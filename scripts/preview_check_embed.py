"""당첨 확인 embed 미리보기용 수동 스크립트.

공개 API로 당첨번호만 조회해서(로그인 없음) 당첨 확인 embed JSON을 만들어
화면에 출력한다. --out PATH를 주면 로또 공 이미지(PNG)도 해당 경로에 저장한다.
디스코드로는 전송하지 않고, 동행복권에 로그인하지도 않는다.

사용법:
    python scripts/preview_check_embed.py [회차] [번호줄 ...]
    python scripts/preview_check_embed.py 1245
    python scripts/preview_check_embed.py 1245 --out /tmp/check.png
    python scripts/preview_check_embed.py 1245 "[A] 자동: 5 12 21 40 41 45" "[B] 수동: 4 5 24 27 36 44"
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.notify.discord import _build_check_embed  # noqa: E402
from app.notify.lotto_image import render_lotto645_check_image  # noqa: E402
from app.results import CheckResult, fetch_lotto645_winning_numbers, parse_lotto645_games  # noqa: E402

_DEFAULT_ROUND = 1245
_DEFAULT_TICKET_LINES = [
    "[A] 자동: 5 12 21 40 41 45",
    "[B] 자동: 4 5 24 27 36 44",
    "[C] 자동: 13 25 28 39 43 44",
]


def main() -> None:
    parser = argparse.ArgumentParser(description="당첨 확인 embed 미리보기 (전송/로그인 없음)")
    parser.add_argument("round", nargs="?", type=int, default=_DEFAULT_ROUND)
    parser.add_argument("tickets", nargs="*", help='번호줄 예: "[A] 자동: 5 12 21 40 41 45"')
    parser.add_argument("--out", metavar="PATH", help="렌더링한 로또 공 이미지(PNG)를 저장할 경로")
    args = parser.parse_args()

    round_no = args.round
    ticket_lines = args.tickets or _DEFAULT_TICKET_LINES

    winning = fetch_lotto645_winning_numbers(round_no)
    if winning is None:
        print(f"(경고) {round_no}회 당첨번호를 가져오지 못했습니다. 기존 포맷으로 출력합니다.", file=sys.stderr)

    check = CheckResult(
        lottery_name="로또6/45",
        round=str(round_no),
        numbers="\n".join(ticket_lines),
        win_result="낙첨",
        prize="-",
        draw_date=winning.draw_date if winning else "",
        winning=winning,
    )
    embed = _build_check_embed(check, "lotto645", round_no)
    print(json.dumps(embed, ensure_ascii=False, indent=2))

    if args.out:
        if winning is None:
            print("(경고) 당첨번호가 없어 이미지를 만들지 않습니다.", file=sys.stderr)
            return
        png = render_lotto645_check_image(parse_lotto645_games(check.numbers), winning)
        with open(args.out, "wb") as f:
            f.write(png)
        print(f"이미지 저장: {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
