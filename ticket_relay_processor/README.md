# TicketRelayProcessor

TicketRelayProcessor는 Python 3.9 이상에서 실행되는 백엔드 프로세스입니다.
지정된 폴더를 주기적으로 폴링하면서 티켓 JSON 파일을 읽고, 대상 API가 준비 상태일 때만 티켓 데이터를 전달합니다.

## 프로젝트 구조

```text
ticket_relay_processor/
├── config.ini.example
├── config.ini                 # 예시 파일을 복사해 생성. git에는 포함되지 않음
├── main.py
├── config.py
├── ticket_watcher.py
├── ticket_files.py
├── api_health_checker.py
├── ticket_forwarder.py
├── ticket_logger.py
├── ticket_type.py
├── processor.py
├── utils.py
├── requirements.txt
├── requirements.lock
├── logs/
│   └── ticket_processing.log
├── tickets/                   # 실행 시 생성
│   ├── processing/
│   ├── processed/
│   └── failed/
└── README.md
```

## 설치

```bash
cd ticket_relay_processor
python -m venv .venv
# Linux/macOS
source .venv/bin/activate
# Windows PowerShell
# .\.venv\Scripts\Activate.ps1
pip install -r requirements.lock
```

`requirements.txt`는 허용 범위이고, 재현 가능한 설치는 `requirements.lock`을 사용합니다.

## 설정

실행 설정은 `config.ini`에서 관리합니다. 저장소의 예시 파일을 복사합니다.

```bash
# Linux/macOS
cp config.ini.example config.ini
# Windows
# copy config.ini.example config.ini
```

```ini
[watch]
directory = ./tickets
poll_interval = 5
file_pattern = *.json
min_stable_seconds = 0.5

[api]
target_url = http://127.0.0.1:8000/tickets
health_check_url = http://127.0.0.1:8000/health
timeout = 10
max_retries = 3
max_delivery_cycles = 20
api_key = change-me

[logging]
log_dir = ./logs
log_level = INFO
log_response_body = false
log_max_bytes = 1048576
log_backup_count = 5
```

설정 항목:

- `watch.directory`: 새 티켓 파일을 감시할 폴더입니다. 상대 경로는 `config.ini`가 있는 폴더 기준으로 해석됩니다. 실행 시 `processing/`, `processed/`, `failed/`를 만듭니다.
- `watch.poll_interval`: 티켓 폴더를 다시 확인하는 주기입니다. 단위는 초입니다.
- `watch.file_pattern`: 감시 glob입니다. 기본값은 `*.json`입니다.
- `watch.min_stable_seconds`: 크기와 mtime이 유지되어야 하는 최소 시간입니다. 크기 0은 안정으로 보지 않습니다.
- `api.target_url`: 티켓 JSON을 전달할 대상 API 엔드포인트입니다.
- `api.health_check_url`: 티켓 전달 전 대상 API 상태를 확인할 헬스체크 엔드포인트입니다.
- `api.timeout`: API 요청 제한 시간입니다. 단위는 초입니다.
- `api.max_retries`: 한 전달 주기 안에서 최초 실패 후 재시도할 횟수입니다.
- `api.max_delivery_cycles`: 같은 파일을 다시 전달하는 주기 상한입니다. 넘기면 `failed/`로 옮깁니다.
- `api.api_key`: 수신 API `X-API-Key`와 같은 공유 비밀입니다.
- `logging.log_dir`: 티켓 처리 이력 로그가 저장될 폴더입니다.
- `logging.log_level`: 애플리케이션 로그와 티켓 처리 이력 로그 레벨입니다.
- `logging.log_response_body`: true이면 이력 로그에 API 응답 본문 앞부분을 남깁니다. 기본값은 false입니다.
- `logging.log_max_bytes`: 애플리케이션 로그 파일 로테이션 크기입니다.
- `logging.log_backup_count`: 보관할 애플리케이션 로그 파일 수입니다.

`set_config`는 `config.ini`를 안전하게 갱신합니다. 이미 실행 중인 프로세서는 시작 시 복사한 값을 쓰므로, 변경을 적용하려면 프로세서를 재시작합니다.

```python
from config import set_config

set_config("watch", "poll_interval", "10")
set_config("api", "target_url", "http://127.0.0.1:8000/tickets")
set_config("logging", "log_level", "INFO")
```

## 실행

이 서비스는 `ticket_relay_processor` 디렉터리를 현재 작업 폴더로 두고 실행합니다.

```bash
python main.py
```

프로세스를 종료하려면 `Ctrl+C`를 누릅니다. 종료 신호를 받으면 백오프 대기를 중단하고, 아직 끝나지 않은 파일은 감시 폴더로 되돌립니다.

## 샘플 티켓 파일

설정된 티켓 폴더에 JSON 파일을 생성합니다. 예: `tickets/ticket-1001.json`

```json
{
  "ticket_id": "TCK-1001",
  "type": 3,
  "subject": "Unable to access account",
  "description": "Customer cannot sign in after password reset.",
  "priority": "high",
  "requester": {
    "name": "Jane Doe",
    "email": "jane@example.com"
  },
  "created_at": "2026-04-25T09:00:00Z"
}
```

필수 필드:

- `type`: `1`부터 `12`까지의 정수 또는 정수 형태의 문자열입니다.

`ticket_id`와 `subject`는 선택 필드입니다. `ticket_id`가 없거나 JSON `null`이면 프로세서가 UUID를 파일에 기록한 뒤 전달합니다.
필수 필드 외의 추가 필드는 그대로 유지되며 대상 API로 함께 전달됩니다.

## 처리 방식

1. ticket watcher는 설정된 폴더를 설정된 주기마다 확인합니다. 구현은 폴링이며 `watchdog`를 쓰지 않습니다.
2. 크기 0이 아니고, 크기와 mtime이 이전 확인과 같으며, `min_stable_seconds`가 지난 `*.json`만 처리 대상으로 봅니다.
3. 전달 전에 파일을 `processing/`으로 옮겨 선점합니다. 기동 시 `processing/`에 남은 파일은 감시 폴더로 되돌립니다.
4. JSON을 먼저 파싱·검증합니다. 실패하면 한 번 더 읽고, 그래도 실패하면 `failed/`로 옮기며 무한 재시도하지 않습니다. API가 내려가 있어도 형식 오류는 격리합니다.
5. 유효한 티켓에 대해서만 헬스체크를 합니다. HTTP 2xx이고 본문의 `status`가 `healthy`, `ready`가 true여야 합니다.
6. 유효한 티켓 JSON은 `api.target_url`로 POST 합니다. `X-API-Key`와 `X-Request-ID`를 붙입니다.
7. HTTP 4xx는 재시도하지 않고 `failed/`로 옮깁니다. 5xx·타임아웃·네트워크 오류만 지수 백오프합니다.
8. 한 주기의 재시도가 소진되면 파일을 감시 폴더로 되돌립니다. `max_delivery_cycles`를 넘기면 `failed/`로 옮깁니다.
9. 성공하면 `processed/`로 옮깁니다. 완료 파일은 자동 삭제하지 않습니다.

같은 감시 폴더를 보는 프로세서가 둘이어도, 먼저 rename에 성공한 프로세스만 파일을 가져갑니다.

## 로그

일반 애플리케이션 로그는 콘솔과 `ticket_relay_processor.log`에 출력됩니다. 설정의 `log_level`을 따르며 크기 기준으로 로테이션합니다. 시각은 UTC ISO 8601입니다.

티켓별 처리 이력은 별도 파일에 JSON Lines 형식으로 기록됩니다.

```text
ticket_relay_processor/logs/ticket_processing.log
```

티켓 처리 이력 로그에는 다음 정보가 포함됩니다.

- 티켓 ID 또는 파일명
- 요청 ID
- 처리 시작 시간
- 처리 종료 시간
- 성공 또는 실패 상태
- 대상 API 응답 상태 코드와 짧은 상태 메시지
- 실패 시 오류 메시지
- 해당 주기의 재시도 횟수
- 처리 소요 시간
- 티켓 내용 요약 (`ticket_id`, `type`, `subject`, `priority`, `status`, `created_at`. 이메일 필드는 넣지 않음)

예시:

```json
{"error_message": null, "filename": "ticket_relay_processor/tickets/processing/ticket-1001.json", "processing_duration_seconds": 0.142381, "processing_end_time": "2026-04-26T03:25:00.142381+00:00", "processing_start_time": "2026-04-26T03:25:00+00:00", "request_id": "2c0b0d2e-6b2a-4f0a-9d1e-7c8a1b2c3d4e", "retry_count": 0, "status": "success", "success": true, "target_api": {"message": "200 OK", "status_code": 200}, "ticket_content_summary": {"field_count": 7, "priority": "high", "subject": "Unable to access account", "ticket_id": "TCK-1001", "type": "3"}, "ticket_id": "TCK-1001"}
```

`ticket_processing.log`는 매일 자동으로 회전됩니다. 회전된 파일명 예시는 다음과 같습니다.

```text
ticket_processing_2026-04-26.log
```

주기마다 성공·실패·재시도 누적 횟수를 애플리케이션 로그에 남깁니다.

## 테스트

```bash
pytest -q
```
