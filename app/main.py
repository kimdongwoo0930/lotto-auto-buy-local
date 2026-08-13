"""앱 진입점.

Phase 1: 구매 + 알림만 수행 (DB/FastAPI 없음). 스케줄러를 기동해서 계속 대기한다.
"""
from __future__ import annotations

import logging

from app.scheduler.jobs import build_scheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

logger = logging.getLogger(__name__)


def main() -> None:
    scheduler = build_scheduler()
    for job in scheduler.get_jobs():
        logger.info("등록된 job: %s (%s)", job.id, job.trigger)
    logger.info("스케줄러 시작 (KST 기준)")
    scheduler.start()


if __name__ == "__main__":
    main()
