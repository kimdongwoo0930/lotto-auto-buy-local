"""디스코드 알림 테스트용 수동 스크립트.

.env의 DISCORD_TOKEN / DISCORD_CHANNEL_ID로 지정된 채널에 테스트 메시지를
하나 보내본다. 실제 구매 결과 포맷(_format_message)이 아니라 간단한 문구만
보낸다 — 봇 토큰/채널 ID/권한이 맞는지만 확인하는 용도.

사용법:
    python scripts/check_discord.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import requests  # noqa: E402

from app.config import settings  # noqa: E402

_API_BASE = "https://discord.com/api/v10"


def main() -> None:
    if not settings.discord_token or not settings.discord_channel_id:
        raise SystemExit("DISCORD_TOKEN / DISCORD_CHANNEL_ID가 .env에 설정되어 있지 않습니다.")

    url = f"{_API_BASE}/channels/{settings.discord_channel_id}/messages"
    headers = {"Authorization": f"Bot {settings.discord_token}"}
    payload = {"content": "✅ lotto-auto-buy-local 알림 테스트 메시지입니다."}

    print(f"디스코드 채널({settings.discord_channel_id})로 테스트 메시지 전송 중...")
    resp = requests.post(url, headers=headers, json=payload, timeout=10)

    if resp.status_code >= 400:
        print(f"❌ 전송 실패 (status={resp.status_code})")
        print(resp.text)
        raise SystemExit(1)

    print("✅ 전송 성공! 디스코드 채널을 확인해보세요.")


if __name__ == "__main__":
    main()
