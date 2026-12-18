# T05 B 모델 작업 결과

- B 모델: Anthropic Claude Sonnet 5.5
- 작성일: 2026-12-17
- 기반: HANDOVER.md, A 구현 커밋 `f3c6cd31`, 문서 커밋 `d7ed2d9`
- 원칙: 실제로 실행해 확인한 것만 "통과"로 기록하고, Mock 검증과 실환경 검증을 구분한다.

## 1. 인수인계 검증 (TC-10)

| 항목 | 결과 |
|---|---|
| 브랜치, 시작 커밋, A 커밋 해시 | 문서와 일치 |
| 구현 코드 | HANDOVER.md 5절 설명과 일치 |
| 문서에 없던 항목 | `tests/verify_assets.py`, `fixtures/aleph-t04/` (기능 영향 없음) |
| 기준선 재현 (사용자 환경, Python 3.14) | test_monitor, test_monitor_web, test_replay, test_resilience 모두 통과 |
| 원본 SHA-256 | 5/5 일치 (A 커밋 상태, B 변경 전) |

B 모델 작업 환경(Python 3.12, 외부 네트워크 차단, 원본 `data/` 없음)에서는
`test_monitor_web.py`, `test_replay.py`를 실행할 수 없었다(원본 DB 필요).
이 두 테스트는 사용자 환경 결과로만 확인했다.

## 2. 변경 내용

| 파일 | 변경 |
|---|---|
| `auto_collect.py` (신규) | 재시도, 주기 수집, 복구 후 재개, 안전 종료, 중복 실행 방지 |
| `monitor.py` | `save_status()`에 프로세스 간 파일 잠금 추가, 프로세스별 임시 파일명 |
| `tests/test_auto_collect.py` (신규) | Mock 기반 자동 복구 검증 (17항목) |
| `tests/test_concurrency.py` (신규) | 다중 프로세스 경합 검증 (4항목) |
| `README.md` | 자동 수집 사용법, 테스트 목록, 구현 범위 문장 정정 |

`collect_live.py`, `app.py`, `database.py`는 수정하지 않았다.

## 3. 설계 결정과 근거

1. **수집과 스케줄링 분리 유지.** A의 설계대로 `collect_once()`는 그대로 두고
   `auto_collect.py`가 "언제 다시 호출할지"만 결정한다.
   실패 시 DB에 쓰지 않는 보장이 그대로 유지된다.
2. **오류별 정책.** `classify_error()` 결과로 분기한다.
   - 일시 오류(timeout, offline, http_error, internal_error): 30초 시작, 2배 증가,
     15분 상한. 시간당 최대 약 4회로 호출을 제한한다. ±20% 지터로 동시 재시도를 분산한다.
   - rate_limit: 5분 시작, 1시간 상한. 한도 초과 상태에서 빠른 재시도는 악화시킨다.
   - auth, schema_error: 재시도로 해결되지 않는다. 그러나 키 교체나 API 복구 후
     자동 재개되도록 30분마다 저속 확인한다(시간당 2회). 로그는 ERROR로 남겨 운영자 조치를 유도한다.
3. **정상 간격 기본값 1시간.** 저장 단위가 일별 레코드(`signal_id`, `record_date`)이므로
   분 단위 수집은 불필요하다. 최소 60초로 제한한다.
4. **연속 실패 횟수는 상태 파일 기준.** 재시작해도 백오프가 이어지고,
   시작 시 이전 장애의 남은 대기 시간을 지킨다.
   systemd 재시작 반복 시의 API 과호출을 막는다.
5. **복구 판정은 기존 `save_status()`에 위임.** stale에서 fresh로 바뀔 때
   `recovery_count`, `last_recovery`가 기록된다. 중복 구현하지 않았다.
6. **동시성 수정.** 기존 임시 파일명이 고정(`live.tmp`)이어서, 다중 프로세스가
   `save_status()`를 호출하면 교체 경합이 발생한다. 경합을 재현해 확인했다(4절).
   POSIX `flock`으로 채널별 읽기-수정-쓰기를 직렬화했다.

## 4. 동시성 검토 (HANDOVER 알려진 제한 5, 6)

6개 프로세스가 `save_status("live", "timeout")`을 각 40회 호출하는 테스트:

| 코드 | 결과 |
|---|---|
| A 원본 `monitor.py` | 크래시: `FileNotFoundError: live.tmp -> live.json` |
| B 수정 `monitor.py` | 240/240 실패 모두 기록, JSON 정상, 임시 파일 잔존 없음 |

SQLite는 `timeout=10`과 `INSERT ... ON CONFLICT`(원자적 upsert)로
다중 프로세스 쓰기에서 30개 일별 행이 유실이나 중복 없이 저장됨을 확인했다.

## 5. 실행 명령어

    python auto_collect.py                    # 1시간 간격, Ctrl+C 또는 SIGTERM으로 종료
    python auto_collect.py --max-cycles 3
    python tests/test_auto_collect.py
    python tests/test_concurrency.py

## 6. 검증 결과

B 모델 환경(변경 후 코드):

| 테스트 | 결과 |
|---|---|
| test_monitor.py | 통과 |
| test_resilience.py | 통과 |
| test_auto_collect.py | 통과 |
| test_concurrency.py | 통과 |
| 실제 프로세스 CLI (차단된 네트워크에서 발생한 실제 offline 장애) | 상태 기록, 재시작 시 남은 대기 적용, 중복 실행 코드 3, SIGTERM 코드 0, `--interval` 하한 검사 통과 |
| 변경 줄 민감 정보 패턴 검사 | 미검출 |

사용자 환경(Python 3.14, 원본 백업 복사본, 변경 후 코드):

| 검증 | 결과 |
|---|---|
| test_monitor, test_monitor_web, test_replay, test_resilience, test_auto_collect, test_concurrency (6종) | 모두 통과 (`set -e`로 순차 실행, 마지막까지 도달) |
| 원본 SHA-256 (`original_before_tests.sha256`) | 변경 후에도 5/5 일치 |
| 푸시 | `origin/t05-api-resilience`에 `T05 B` 커밋 반영 확인 (`23df549`) |

실제 API 검증 (사용자 환경, 테스트 복사본, `python auto_collect.py --interval 60 --max-cycles 6`):

| 항목 | 결과 |
|---|---|
| 시도 결과 | 6회 모두 `result=none` (약 61초 간격, 16:18:44 ~ 16:23:51) |
| 종료 | `Stopped after 6 attempt(s)` 정상 종료 |
| 상태 파일 | `fresh`, `error_code=none`, `consecutive_failures=0`, `total_failures=0`, `recovery_count=0` |
| DB | `2026-12-17` 행 1개(값 5.6, `fetched_at` 16:23:51). 같은 날짜는 upsert로 덮어쓰기. 12-16, 12-15 행 보존 |
| 원본 데이터 | 이 실행 후에도 SHA-256 5/5 일치 (실행은 복사본에서만 수행) |

이 실행에서는 **장애가 발생하지 않았다.** 실제 장애 및 복구는 관측하지 못했다.

## 7. TC-01 ~ TC-12 최종 평가

| ID | 항목 | 평가 | 근거와 한계 |
|---|---|---|---|
| TC-01 | 기존 대시보드 정상 작동 | 통과 | 변경 후 `test_monitor_web.py`를 사용자 환경에서 통과 (LIVE/REPLAY 대시보드, 모니터 페이지) |
| TC-02 | 정상 API 데이터 수집 | 통과 (실환경) | 사용자 환경에서 실제 Open-Meteo 호출 6회 연속 성공, DB 저장 확인 (6절). 테스트 복사본 기준 |
| TC-03 | 연결 실패 예외 처리 | Mock 통과 + 실제 offline 1회 관측 | 차단된 네트워크에서 실제 ConnectionError 처리 확인 |
| TC-04 | 타임아웃 예외 처리 | Mock 통과 | |
| TC-05 | 잘못된 API 응답 저장 방지 | Mock 통과 | |
| TC-06 | 마지막 정상 데이터 유지 | Mock 통과 | 5회 연속 재시도 후에도 행 동일 |
| TC-07 | 정상 및 장애 상태 구분 | Mock 통과 | |
| TC-08 | 자동 복구 및 수집 재개 | Mock 통과, 실제 장애 복구 미검증 | Mock: 장애 4회 후 사용자 개입 없이 복구, 복구 기록, 정상 간격 복귀. 실환경 실행은 장애 없이 6회 정상이어서 복구 경로가 실행되지 않음 |
| TC-09 | 기존 데이터 보존 | 통과 | 변경 후 원본 SHA-256 5/5 일치. Mock 장애 중 기존 행 보존, 실환경 수집에서도 이전 날짜 행 보존 |
| TC-10 | 인수인계 기반 실행 재현 | 통과 | 1절 |
| TC-11 | 미완료 기능 구현 | 통과 (Mock 기준) | 자동 재시도, 자동 재개, 안전 종료, 동시성 보강 |
| TC-12 | 민감 정보 노출 방지 | 부분 검사 통과 | 알려진 패턴 검사만 수행. 완전한 보안 검증이 아님 |

## 8. 제한 사항

1. 실제 API 정상 수집은 약 5분(6회)만 확인했다. 장시간(수 시간~수 일) 운영, 날짜 경계 통과,
   실제 장애 발생과 복구는 검증하지 않았다. 장애 및 복구 로직은 Mock과 실제 offline 1회 관측에 근거한다.
2. 신규 필드의 웹 UI 표시는 여전히 미검증이다(HANDOVER 제한 3).
3. 파일 잠금은 POSIX `fcntl` 기반이다. Windows에서는 잠금이 비활성화된다.
4. `Retry-After` 헤더를 읽지 않는다(`classify_error()`가 전달하지 않음). rate_limit은 고정 정책이다.
5. Flask 웹 서버와 `auto_collect.py`를 동시에 실제로 가동한 시험은 하지 않았다.
   동시성은 다중 프로세스 Mock 테스트(`test_concurrency.py`)로만 검증했다.
6. DB 저장과 상태 저장은 여전히 단일 트랜잭션이 아니다(HANDOVER 제한 7).
   프로세스가 둘 사이에서 종료되면 DB에는 데이터가 있으나 상태는 이전 값일 수 있다.
7. 모니터링 파일 저장 실패 시 `collect_once()`가 예외를 전파한다. `auto_collect.py`는
   이를 잡아 `internal_error`로 재시도하지만 상태 파일에는 기록되지 않는다.
8. 시계 조정(NTP 등)으로 시작 시 대기 시간 계산이 어긋날 수 있다(최대 한 번의 백오프).
9. 오래 실행하는 자동 수집은 서비스 관리자(systemd 등) 등록을 하지 않았다.
10. HANDOVER 제한 9(평가용 sealed_readings.json 등 미확인 파일)는 다루지 않았다.
11. 실제 작업 시간과 요청 횟수는 사용자 측 과제 페이지에서 기록한다.
