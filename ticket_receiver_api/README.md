# TicketReceiverAPI

TicketReceiverAPI는 Relay Processor로부터 전달받은 JSON 티켓을 수신하여, `type` 값에 따라 12개의 전용 핸들러 중 하나로 라우팅하고 접수 확인 결과를 반환하는 경량 FastAPI 서비스입니다. Health Check와 간단한 메트릭 엔드포인트도 제공합니다.

핸들러는 타입별 라우팅과 접수 확인을 수행합니다. 외부 업무 시스템 연동은 이 저장소 범위에 없습니다.

## 프로젝트 구조

```text
ticket_receiver_api/
├── main.py
├── config.py
├── models.py
├── handlers.py
├── dispatcher.py
├── ticket_type.py
├── idempotency.py
├── metrics.py
├── utils.py
├── requirements.txt
├── requirements.lock
├── README.md
└── .env.example
```

## 설치 방법

```bash
cd ticket_receiver_api
python -m venv .venv
# Linux/macOS
source .venv/bin/activate
# Windows
# .venv\Scripts\activate
pip install -r requirements.lock
```

`requirements.txt`는 허용 범위이고, 재현 가능한 설치는 `requirements.lock`을 사용합니다.

## 설정 (Configuration)

환경 변수로 설정을 관리하며, pydantic-settings를 사용합니다.
모든 변수는 `TICKET_RECEIVER_` 접두사를 가집니다.

`.env.example` 파일을 복사하여 사용하세요:

```bash
# Linux/macOS
cp .env.example .env
# Windows
# copy .env.example .env
```

`.env`의 `TICKET_RECEIVER_API_KEY`를 운영 값으로 바꿉니다. 키가 비어 있고 `TICKET_RECEIVER_AUTH_DISABLED`가 false이면 서버가 기동하지 않습니다.

## 주요 설정 항목

- `TICKET_RECEIVER_HOST`: 서버 바인딩 호스트 (기본값: `127.0.0.1`)
- `TICKET_RECEIVER_PORT`: 서버 포트 (기본값: `8000`)
- `TICKET_RECEIVER_API_KEY`: `POST /tickets`와 `GET /metrics` 공유 비밀
- `TICKET_RECEIVER_AUTH_DISABLED`: 로컬 개발에서만 `true`로 인증 생략 (기본값: `false`)
- `TICKET_RECEIVER_CORS_ORIGINS`: CORS 허용 Origin. 기본값은 빈 문자열이며, 브라우저 호출이 필요할 때만 origin을 적습니다. `*`는 명시할 때만 사용합니다.
- `TICKET_RECEIVER_IDEMPOTENCY_DB`: 처리된 `ticket_id` SQLite 경로 (기본값: `./data/ticket_idempotency.sqlite`)
- `TICKET_RECEIVER_LOG_LEVEL`: 로그 레벨 (기본값: `INFO`)
- `TICKET_RECEIVER_LOG_FILE`: 로그 파일 경로 (기본값: `ticket_receiver_api.log`)
- `TICKET_RECEIVER_LOG_MAX_BYTES`: 로그 파일 로테이션 크기 (기본값: `1048576`)
- `TICKET_RECEIVER_LOG_BACKUP_COUNT`: 보관할 로테이션 파일 수 (기본값: `5`)
- `TICKET_RECEIVER_RELOAD`: 개발용 reload 활성화 (기본값: `false`)

운영에서 외부 인터페이스에 바인딩하려면 `TICKET_RECEIVER_HOST=0.0.0.0`을 설정 파일에서 명시합니다.

## 실행 방법

이 서비스는 `ticket_receiver_api` 디렉터리를 현재 작업 폴더로 두고 실행합니다.

```bash
python main.py
```

또는 uvicorn 직접 실행:

```bash
uvicorn main:app --host 127.0.0.1 --port 8000
```

API 문서는 다음 주소에서 확인할 수 있습니다:

- `http://localhost:8000/docs`
- `http://localhost:8000/redoc`

## 주요 엔드포인트

### GET /health

인증 없이 호출합니다. 프로세스가 살아 있고 멱등 저장소를 열 수 있으면 `ready`가 true입니다. 저장소를 열 수 없으면 HTTP 503을 반환합니다.

```bash
curl http://127.0.0.1:8000/health
```

반환 예시:

```json
{
  "status": "healthy",
  "ready": true,
  "timestamp": "2026-04-25T14:00:00.000000Z",
  "checks": {
    "idempotency_store": "ok",
    "dispatcher": "ok"
  }
}
```

### GET /metrics

`X-API-Key`가 필요합니다. 수신·재생·거절·실패 카운터를 반환합니다.

### POST /tickets

JSON 티켓을 받습니다. `X-API-Key` 헤더가 필요합니다. 필수 필드는 `type`이며, 값은 `1`부터 `12`까지의 정수 또는 정수 형태의 문자열입니다. 범위를 벗어나면 HTTP 422를 반환합니다.

같은 `ticket_id`로 다시 요청하면 핸들러를 다시 실행하지 않고 저장된 응답을 반환합니다. `ticket_id`가 없거나 JSON `null`이면 UUID를 만듭니다.

```bash
curl -X POST http://127.0.0.1:8000/tickets \
  -H "Content-Type: application/json" \
  -H "X-API-Key: change-me" \
  -d "{\"type\": 3, \"title\": \"Sample Ticket\", \"data\": {\"source\": \"relay\"}}"
```

반환 예시:

```json
{
  "status": "success",
  "message": "Ticket processed successfully",
  "type": 3,
  "ticket_id": "5ec78f63-d775-4d50-ad32-af44f84b40fa",
  "result": {
    "ticket_id": "5ec78f63-d775-4d50-ad32-af44f84b40fa",
    "handler": "handle_type_3",
    "accepted": true
  }
}
```

## 티켓 Type 속성 데이터별 반환 예시

Type `1`:

```bash
curl -X POST http://127.0.0.1:8000/tickets -H "Content-Type: application/json" -H "X-API-Key: change-me" -d "{\"type\": 1, \"title\": \"Login issue\"}"
```

Type `6`:

```bash
curl -X POST http://127.0.0.1:8000/tickets -H "Content-Type: application/json" -H "X-API-Key: change-me" -d "{\"type\": 6, \"title\": \"Billing update\", \"data\": {\"account_id\": \"A-100\"}}"
```

Type 문자열 `12`:

```bash
curl -X POST http://127.0.0.1:8000/tickets -H "Content-Type: application/json" -H "X-API-Key: change-me" -d "{\"type\": \"12\", \"title\": \"Escalation\"}"
```

Unknown type:

```bash
curl -X POST http://127.0.0.1:8000/tickets -H "Content-Type: application/json" -H "X-API-Key: change-me" -d "{\"type\": 99, \"title\": \"Unknown\"}"
```

HTTP `422 Unprocessable Entity`를 반환합니다.

요청마다 `X-Request-ID`를 받거나 생성하고, 응답 헤더와 로그에 남깁니다.

## Logging

로그는 stdout과 설정된 로그 파일에 모두 기록됩니다. 파일은 크기 기준으로 로테이션합니다.
기본 형식의 시각은 UTC ISO 8601입니다.

```text
2026-04-25T14:00:00+00:00 | INFO     | main | TicketReceiverAPI starting
```

## 테스트

```bash
TICKET_RECEIVER_API_KEY=test-key pytest -q
```
