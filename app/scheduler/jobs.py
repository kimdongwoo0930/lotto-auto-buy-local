"""APScheduler 기반 KST 스케줄링.

게임(lotto645/win720) x 동작(구매/결과확인) 조합으로 총 4개 job을 각자
cron으로 돌린다 (.env의 *_SCHEDULE_CRON / *_CHECK_SCHEDULE_CRON).
"""
from __future__ import annotations

import logging
from zoneinfo import ZoneInfo

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from app.config import settings
from app.notify.discord import notify_check_result, notify_purchase_result
from app.purchase.lotto645 import buy_lotto645
from app.purchase.lotto645 import current_round as lotto645_current_round
from app.purchase.win720 import buy_win720
from app.purchase.win720 import current_round as win720_current_round
from app.results import check_lotto645_result, check_win720_result

logger = logging.getLogger(__name__)

KST = ZoneInfo("Asia/Seoul")


def _run_purchase_job(buy_fn, label: str) -> None:
    """구매 함수를 실행하고 결과를 알림으로 보내는 공통 job 로직.

    구매 자체의 예외는 buy_fn에서 PurchaseResult(status="fail")로 변환되어
    돌아오는 것을 전제로 한다. 알림 전송 실패까지 job이 죽으면 스케줄러가
    중단될 수 있으니 여기서 최종 방어한다.
    """
    try:
        result = buy_fn()
    except Exception:
        logger.exception("%s 구매 중 예외 발생", label)
        return

    try:
        notify_purchase_result(result)
    except Exception:
        logger.exception("%s 알림 전송 중 예외 발생", label)


def _run_check_job(check_fn, current_round_fn, lottery_type: str) -> None:
    """당첨 결과를 조회하고 알림으로 보내는 공통 job 로직."""
    round_no = int(current_round_fn())
    try:
        check = check_fn(round_no)
    except Exception:
        logger.exception("%s 결과 확인 중 예외 발생 (round=%s)", lottery_type, round_no)
        return

    try:
        notify_check_result(check, lottery_type, round_no)
    except Exception:
        logger.exception("%s 결과 알림 전송 중 예외 발생 (round=%s)", lottery_type, round_no)


def run_lotto645_job() -> None:
    _run_purchase_job(buy_lotto645, "lotto645")


def run_win720_job() -> None:
    _run_purchase_job(buy_win720, "win720")


def run_lotto645_check_job() -> None:
    _run_check_job(check_lotto645_result, lotto645_current_round, "lotto645")


def run_win720_check_job() -> None:
    _run_check_job(check_win720_result, win720_current_round, "win720")


def build_scheduler() -> BlockingScheduler:
    scheduler = BlockingScheduler(timezone=KST)

    jobs = [
        (run_lotto645_job, settings.lotto645_schedule_cron, "lotto645_purchase"),
        (run_win720_job, settings.win720_schedule_cron, "win720_purchase"),
        (run_lotto645_check_job, settings.lotto645_check_schedule_cron, "lotto645_check"),
        (run_win720_check_job, settings.win720_check_schedule_cron, "win720_check"),
    ]
    for func, cron, job_id in jobs:
        trigger = CronTrigger.from_crontab(cron, timezone=KST)
        scheduler.add_job(func, trigger, id=job_id)

    return scheduler
