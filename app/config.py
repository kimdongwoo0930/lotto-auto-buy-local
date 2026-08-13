"""환경변수 기반 설정 로더.

.env(또는 실제 환경변수)에서 값을 읽어 Settings로 제공한다.
DB 관련 설정(MYSQL_*)은 Phase 1.5에서 추가한다.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _get_int(key: str, default: int) -> int:
    value = os.getenv(key)
    return int(value) if value else default


@dataclass(frozen=True)
class Settings:
    # 동행복권 로그인 정보
    dhlottery_id: str = os.getenv("DHLOTTERY_ID", "")
    dhlottery_password: str = os.getenv("DHLOTTERY_PASSWORD", "")

    # 구매 설정
    lotto645_buy_count: int = _get_int("LOTTO645_BUY_COUNT", 5)
    win720_buy_count: int = _get_int("WIN720_BUY_COUNT", 2)

    # 알림: 디스코드 봇 토큰 + 채널 ID로 REST API 호출만 한다 (게이트웨이 연결 불필요)
    discord_token: str = os.getenv("DISCORD_TOKEN", "")
    discord_channel_id: str = os.getenv("DISCORD_CHANNEL_ID", "")

    # 스케줄: KST 기준 cron 표현식 (분 시 일 월 요일)
    # 기본값은 예전 GitHub Actions 프로젝트에서 검증된 시각을 그대로 승계
    # (lotto645: 토요일 추첨 전 금요일 낮, win720: 목요일 추첨 전 수요일 낮)
    lotto645_schedule_cron: str = os.getenv("LOTTO645_SCHEDULE_CRON", "0 12 * * 5")
    win720_schedule_cron: str = os.getenv("WIN720_SCHEDULE_CRON", "0 12 * * 3")

    # 당첨 확인 스케줄: 각 추첨 당일 저녁 (구매 다음 날, 추첨 이후)
    lotto645_check_schedule_cron: str = os.getenv("LOTTO645_CHECK_SCHEDULE_CRON", "0 22 * * 6")
    win720_check_schedule_cron: str = os.getenv("WIN720_CHECK_SCHEDULE_CRON", "0 22 * * 4")


settings = Settings()
