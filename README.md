# 오늘의 진짜 정보판 — 데이터가 안 올 때

ALEPH Studio T04 Project

## 1. 프로젝트 개요

서울의 날씨 데이터를 시각화하고 외부 API 장애 발생 시
마지막 정상 데이터를 보존하는 모니터링 대시보드입니다.

외부 데이터의 정상 조회뿐 아니라 장애 감지, 오류 분류,
기존 데이터 보존 및 정상 복구를 구현하는 것을 목표로 합니다.

## 2. 주요 기능

### LIVE — 실제 날씨 데이터

- Open-Meteo 공개 API 연동
- 서울 현재 기온 조회
- 최근 7일 최고·평균·최저 기온 시각화
- 데이터 출처 및 조회 시각 표시
- Asia/Seoul 기준 일별 기록 저장
- 동일 날짜 중복 저장 방지
- 이전 기록 대비 변화량 계산
- 마지막 조회 결과에 따른 API 상태 표시

### REPLAY — 합성 장애 대응 테스트

- 정상 데이터 저장
- 동일 날짜 데이터 갱신
- 다음 날짜 신규 기록 생성
- Timeout 장애
- 인증 오류 (401)
- 호출 제한 오류 (429)
- 네트워크 연결 장애
- 데이터 구조 오류
- 마지막 정상값 보존
- 정상 복구 및 변화량 계산

LIVE 데이터와 REPLAY 합성 데이터는 분리하여 관리합니다.

## 3. 기술 스택

- OS: Lubuntu
- Language: Python
- Backend: Flask
- Database: SQLite
- Frontend: HTML, CSS, JavaScript
- Validation: JSON Schema
- HTTP Client: Requests
- Version Control: Git / GitHub

## 4. 데이터 출처

- Open-Meteo: https://open-meteo.com/
- 서울 좌표: 37.5665, 126.9780
- 시간대: Asia/Seoul
- 단위: Celsius

날씨 데이터는 모델 기반 데이터이며
직접 측정한 관측소 실측값과 다를 수 있습니다.

최근 7일 그래프는 조회 당일을 제외한
이전 7일의 일별 기온 데이터를 표시합니다.

## 5. 시스템 구조

Open-Meteo API
    -> Python Adapter
    -> Data Validation
    -> SQLite / JSON Storage
    -> Flask
    -> Monitoring Dashboard

## 6. 실행 방법

Python 가상환경을 생성합니다.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

초기 데이터를 수집합니다.

```bash
python database.py
python collect_live.py
python historical_adapter.py
```

Flask 개발 서버를 실행합니다.

```bash
python app.py
```

브라우저 접속 주소:

http://127.0.0.1:5000/

## 7. API 경로

| Endpoint | Description |
|---|---|
| / | LIVE Dashboard |
| /replay | REPLAY Dashboard |
| /api/live/history | Live daily records |
| /api/historical | Historical weather |
| /api/monitor/status | API monitoring status |
| /api/replay/state | Replay state |

## 8. 테스트

```bash
python tests/test_replay.py
python tests/test_monitor.py
python tests/test_monitor_web.py
python tests/test_resilience.py
python tests/test_auto_collect.py
python tests/test_concurrency.py
```

`test_replay.py`는 Replay 데이터를 초기화하므로
원본이 아닌 복사본에서 실행합니다.

## 9. 공식 합성 테스트 자료

fixtures/aleph-t04/ 폴더에는
ALEPH T04 공개 합성 fixture, 원본 그대로
보관되어 있습니다.

합성 데이터는 실제 날씨 정보가 아닙니다.

## 10. 구현 범위

API 모니터링은 수동 조회(대시보드 새로고침)와
자동 수집(`auto_collect.py`) 양쪽의 결과를 기준으로 합니다.

외부 API 조회에 실패하면 오류 상태를 표시하고
기존 정상 데이터를 유지합니다.

## 11. 자동 수집 및 복구 (T05)

```bash
python auto_collect.py                  # 1시간 간격, 종료: Ctrl+C
python auto_collect.py --interval 1800  # 간격 변경 (최소 60초)
python auto_collect.py --max-cycles 3   # 3회 시도 후 종료
```

| 오류 | 재시도 정책 |
|---|---|
| timeout, offline, http_error, internal_error | 30초 시작, 2배씩 증가, 최대 15분, ±20% 지터 |
| rate_limit | 5분 시작, 2배씩 증가, 최대 1시간 |
| auth, schema_error | 재시도로 해결되지 않으므로 30분 간격 저속 확인 |
| 성공 | 기본 간격으로 복귀, 복구 기록 |

- 실패해도 DB에 쓰지 않으므로 마지막 정상 데이터가 유지됩니다.
- 재시작해도 이전 장애의 남은 대기 시간을 지킵니다.
- 중복 실행은 종료 코드 3으로 거부됩니다.
- SIGINT/SIGTERM 시 진행 중인 수집을 마치고 종료합니다(코드 0).
- 상태 파일은 프로세스 간 파일 잠금으로 보호됩니다(Linux/macOS).
