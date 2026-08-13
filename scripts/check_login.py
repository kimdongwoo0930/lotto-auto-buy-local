"""동행복권 로그인 + 잔액조회만 하는 수동 테스트 스크립트.

구매는 하지 않는다 (읽기 전용). .env의 DHLOTTERY_ID/DHLOTTERY_PASSWORD가
실제로 유효한지 돈 쓰지 않고 확인하고 싶을 때 실행한다.

사용법:
    python scripts/check_login.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dhapi.domain.user import User  # noqa: E402
from dhapi.endpoint.lottery_stdout_printer import LotteryStdoutPrinter  # noqa: E402
from dhapi.port.lottery_client import LotteryClient  # noqa: E402

from app.config import settings  # noqa: E402


def _mask(value: str) -> str:
    if len(value) <= 3:
        return "*" * len(value)
    return value[:3] + "*" * (len(value) - 3)


def main() -> None:
    if not settings.dhlottery_id or not settings.dhlottery_password:
        raise SystemExit("DHLOTTERY_ID / DHLOTTERY_PASSWORD가 .env에 설정되어 있지 않습니다.")

    print(f"로그인 시도 중... (id={_mask(settings.dhlottery_id)})")
    user = User(settings.dhlottery_id, settings.dhlottery_password)
    client = LotteryClient(user, LotteryStdoutPrinter())  # 생성자에서 실제 로그인 수행
    print("✅ 로그인 성공\n")

    client.show_balance()  # 읽기 전용, 구매 아님


if __name__ == "__main__":
    main()
