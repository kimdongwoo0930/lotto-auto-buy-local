"""구매 모듈 공용 타입.

DB 테이블(purchases)과 필드를 최대한 맞춰뒀다.
Phase 1.5에서 DB를 붙일 때 이 객체를 그대로 저장하면 되도록 하기 위함.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

LotteryType = Literal["lotto645", "win720"]
PurchaseStatus = Literal["success", "fail"]


@dataclass
class PurchaseResult:
    type: LotteryType
    round: int | None = None
    # lotto645: [[1, 2, 3, 4, 5, 6], ...] (게임당 6개 번호)
    # win720:   [{"group": 1, "number": "123456"}, ...] (조 + 6자리 번호)
    # DB에는 그냥 JSON 컬럼으로 들어갈 값이라 타입을 강하게 고정하지 않는다.
    numbers: list = field(default_factory=list)
    amount: int = 0
    bought_at: datetime = field(default_factory=datetime.now)
    status: PurchaseStatus = "fail"
    message: str = ""
    # 구매 직후 남은 예치금 (원). 조회 실패 시 None (구매 자체는 성공했을 수 있음).
    balance_after: int | None = None
