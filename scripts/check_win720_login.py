"""연금복권720+ 로그인만 테스트하는 수동 스크립트.

구매는 하지 않는다. .env의 DHLOTTERY_ID/DHLOTTERY_PASSWORD로
el.dhlottery.co.kr(연금복권 전용 도메인) 세션까지 정상적으로 열리는지만
확인한다 (_Win720Client 생성자 = 로그인. .buy()를 호출하지 않으면 구매 안 됨).

사용법:
    python scripts/check_win720_login.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.config import settings  # noqa: E402
from app.purchase.win720 import _Win720Client  # noqa: E402


def _mask(value: str) -> str:
    if len(value) <= 3:
        return "*" * len(value)
    return value[:3] + "*" * (len(value) - 3)


def main() -> None:
    if not settings.dhlottery_id or not settings.dhlottery_password:
        raise SystemExit("DHLOTTERY_ID / DHLOTTERY_PASSWORD가 .env에 설정되어 있지 않습니다.")

    print(f"연금복권 로그인 시도 중... (id={_mask(settings.dhlottery_id)})")
    client = _Win720Client(settings.dhlottery_id, settings.dhlottery_password)
    print("✅ 로그인 성공 (el.dhlottery.co.kr 세션 확보)")
    print(f"   DHJSESSIONID 확보 여부: {'OK' if client._key_code else 'FAIL'} (길이 {len(client._key_code)})")


if __name__ == "__main__":
    main()
