# lotto-auto-buy-local

맥미니 24h 서버에서 Docker로 돌리는 로또 자동구매 시스템.
GitHub Actions의 UTC cron 문제를 피하려고 로컬 서버(APScheduler, KST)로 전환.

## 현재 상태

Phase 1(자동구매 + 알림) 진행 중. DB(MySQL)/FastAPI는 아직 붙이지 않았고,
`app/purchase/types.py`의 `PurchaseResult`가 나중에 `purchases` 테이블 스키마와
그대로 맞물리도록 필드를 미리 맞춰뒀다.

## 구조

```
app/
├── purchase/
│   ├── types.py      # PurchaseResult (구매 결과 공용 타입)
│   ├── lotto645.py   # 로또 6/45 자동구매 (dhapi의 LotteryClient 직접 사용)
│   └── win720.py     # 연금복권 720+ 자동구매 (dhapi 미지원이라 자체 구현)
├── notify/
│   └── discord.py    # 디스코드 봇 토큰(REST API)으로 알림 전송
├── scheduler/
│   └── jobs.py        # APScheduler, KST 기준 cron 스케줄
├── config.py           # .env 기반 설정
└── main.py             # 진입점 (스케줄러 기동)

scripts/
└── check_login.py    # 로그인+잔액조회만 하는 수동 테스트 (구매 안 함)
```

알림은 카카오 대신 디스코드를 쓴다. 카카오 REST API는 액세스 토큰이 주기적으로
만료돼서 갱신 로직을 계속 관리해야 하는데, 디스코드 봇 토큰은 한 번 발급받으면
만료 걱정이 없다. 봇을 상시 띄워서 게이트웨이에 연결해둘 필요도 없이, 구매
끝나고 REST API로 메시지 한 번 POST하는 fire-and-forget 방식이라 가볍다.
지금은 성공/실패 정도만 간단히 보내고, 상세 조회는 Phase 2 GUI에서 하는 걸로
역할을 나눈다.

**win720은 dhapi가 지원하지 않는다.** dhapi는 lotto645 전용 라이브러리라
`app/purchase/win720.py`는 예전 프로젝트(`../lotto-auto-buy`, GitHub Actions
버전)의 `src/win720.py`에서 이미 검증된 자체 구현(el.dhlottery.co.kr 직접
호출, RSA 로그인 + AES 암복호화)을 그대로 포팅한 것이다.

## 개발 순서 (Phase 1)

1. ~~프로젝트 구조 생성~~
2. ~~`purchase/lotto645.py` — dhapi 연동 (로그인 → 자동구매 → 결과 파싱)~~
3. ~~`purchase/win720.py` — 예전 프로젝트 구현 포팅~~
4. ~~`scheduler/jobs.py` — win720도 스케줄에 등록, 동작 확인~~
5. `notify/discord.py` — 봇 채널 ID 설정 후 실제 전송 테스트
6. `Dockerfile` / `docker-compose.yml` — 맥미니에서 `docker compose up -d`

DB(MySQL), FastAPI는 Phase 1.5에서 추가.

## 실행 (로컬, DB 없이)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # 값 채우기
python -m app.main
```
