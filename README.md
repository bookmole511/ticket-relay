# Ticket Processing System

**End-to-End Ticket Relay & Processing Platform**

디렉토리에 생성된 티켓 파일을 주기적으로 감시 → Health Check → FastAPI 서버로 전달 → Type(1~12)에 따라 라우팅하고 접수 확인을 반환하는 **티켓 처리 시스템**입니다.

## 프로젝트 구성

- **ticket_relay_processor** — Producer (Watcher + Health Check + Forwarder)
- **ticket_receiver_api** — Consumer (FastAPI + Type Dispatcher)

## 기술 스택
- Python 3.9+
- FastAPI
- requests, pydantic
- 폴더 폴링 워처 (`watchdog` 미사용)

## 빠른 시작

```bash
# 1. Repository 클론
git clone https://github.com/bookmole511/ticket-relay.git
cd ticket-relay

# 2. Receiver API 설정과 실행
cd ticket_receiver_api
python -m venv .venv
# Linux/macOS
source .venv/bin/activate
# Windows
# .venv\Scripts\activate
pip install -r requirements.lock
cp .env.example .env
# .env의 TICKET_RECEIVER_API_KEY를 바꾼 뒤
python main.py

# 3. Relay Processor 설정과 실행 (새 터미널)
cd ../ticket_relay_processor
python -m venv .venv
# Linux/macOS
source .venv/bin/activate
# Windows
# .venv\Scripts\activate
pip install -r requirements.lock
cp config.ini.example config.ini
# config.ini의 api.api_key를 수신 API와 같게 맞춘 뒤
python main.py
```

Windows PowerShell에서는 `copy .env.example .env`, `copy config.ini.example config.ini`를 사용합니다.

티켓 JSON은 프로세서 실행 시 만들어지는 `ticket_relay_processor/tickets/`에 넣습니다. 성공한 파일은 `tickets/processed/`, 영구 실패한 파일은 `tickets/failed/`로 이동합니다.

## 테스트

```bash
cd ticket_receiver_api
pip install -r requirements.lock
TICKET_RECEIVER_API_KEY=test-key pytest -q

cd ../ticket_relay_processor
pip install -r requirements.lock
pytest -q
```
