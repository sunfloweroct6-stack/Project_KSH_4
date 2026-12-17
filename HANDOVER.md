# T05 AI 세션 간 컨텍스트 인수인계

## 1. 프로젝트 개요

- 과제: T05 AI 세션 간 컨텍스트 인수인계와 작업 재개 검증
- 기반 프로젝트: T04 날씨 데이터 대시보드
- 개선 주제: API 장애 대응 및 자동 복구
- 작성일: 2026-12-17
- A 모델: OpenAI ChatGPT (GPT-6.2 Sol)
- B 모델: Anthropic Claude (실제 모델명 기록 필요)
- 모델별 작업 시간 상한: 90분
- 모델별 요청 횟수 상한: 20회

B 모델은 A 모델의 이전 대화를 참조하지 않고
본 문서와 프로젝트 저장소만으로 작업을 재개한다.

## 2. 개발 환경

- OS: Lubuntu (Ubuntu 26.04.1 LTS)
- Python: 3.14.4
- Framework: Flask
- Database: SQLite
- API: Open-Meteo
- 대상 지역: 대한민국 서울
- 시간대: Asia/Seoul
- 프로젝트: ~/t04-dashboard
- 가상환경: ~/t04-dashboard/.venv
- 웹 주소: http://127.0.0.1:5000

환경 활성화:

    cd ~/t04-dashboard
    source .venv/bin/activate

웹 실행:

    python app.py

## 3. Git 저장소

저장소:
https://github.com/sunfloweroct6-stack/Project_KSH_4

작업 브랜치:
t05-api-resilience

T05 시작 커밋:
776856f5a34ed3ab6d9a72babdd3d8ae92f00e10

A 모델 구현 커밋:
f3c6cd31d997afd9fb8959d5cbeaefd943aee510

커밋 메시지:
T05 A: Improve API failure handling and resilience monitoring

커밋 시각:
2026-12-17 14:42:40 +0900

변경 파일:
- monitor.py
- collect_live.py
- tests/test_resilience.py

코드 변경량: 276 insertions, 24 deletions

기존 main 브랜치는 유지한다.
T05 작업은 전용 브랜치에서 진행한다.

## 4. 주요 파일 및 데이터

| 파일 | 역할 |
|---|---|
| app.py | Flask 대시보드 및 API |
| live_adapter.py | 실시간 API 호출 및 검증 |
| historical_adapter.py | 과거 날씨 데이터 수집 |
| database.py | SQLite 저장 및 조회 |
| monitor.py | 장애 분류 및 상태 기록 |
| collect_live.py | 실시간 데이터 수집 |
| comparison.py | 데이터 비교 |
| replay_engine.py | 장애 시나리오 재현 |
| evaluation.py | 읽기 전용 평가 데이터 조회 |
| tests/test_monitor.py | 모니터링 검사 |
| tests/test_monitor_web.py | 웹 기능 검사 |
| tests/test_replay.py | Replay 검사 |
| tests/test_resilience.py | T05 신규 기능 검사 |

원본 데이터:

- data/live/readings.db
- data/replay/readings.db
- data/historical/weather_history.json
- data/monitor/live.json
- data/monitor/historical.json

데이터와 백업 파일은 삭제하거나 초기화하지 않는다.
민감 정보 및 실제 수집 데이터는 Git에 등록하지 않는다.

## 5. A 모델 수행 작업

### 사전 준비

- 기존 Git 상태 및 원격 변경 사항 확인
- Fast-forward 방식으로 시작 커밋 동기화
- T05 전용 브랜치 생성
- SQLite 백업 및 integrity_check 검사
- SHA-256 기반 데이터 무결성 검사
- 독립된 테스트 환경 구성
- 기존 테스트 3/3 통과 확인

### monitor.py 개선

기존 상태 필드와의 호환성을 유지하면서
다음 필드를 추가하였다.

| 필드 | 의미 | 기본값 |
|---|---|---|
| consecutive_failures | 연속 실패 횟수 | 0 |
| total_failures | 누적 실패 횟수 | 0 |
| outage_started_at | 현재 장애 시작 시각 | None |
| last_failure | 마지막 실패 시각 | None |
| last_recovery | 마지막 복구 시각 | None |
| recovery_count | 누적 복구 횟수 | 0 |

장애 발생 시 마지막 정상 수집 시각을 보존한다.
연속 장애 시 최초 장애 시작 시각을 유지한다.
정상 수집 시 연속 실패 횟수를 초기화한다.
stale에서 fresh로 변경되면 복구를 기록한다.
live와 historical 상태는 독립적으로 유지한다.

기존 상태 JSON에 없는 신규 필드는 기본값으로 처리한다.
과거 누적 장애 횟수는 확인할 수 없으므로 소급하지 않는다.

장애 분류:
timeout, auth, rate_limit, offline,
schema_error, http_error, internal_error

정상 error_code: none

### collect_live.py 개선

collect_once() 함수를 추가하였다.

    from collect_live import collect_once
    state = collect_once()

한 번의 데이터 수집을 수행하고
모니터링 상태 dictionary를 반환한다.

정상 처리:
API 호출 -> 데이터 검증 -> SQLite 저장
-> 정상 상태 기록 -> 상태 반환

장애 처리:
API 호출 또는 검증 실패 -> 장애 분류
-> 기존 데이터 보존 -> 장애 상태 기록 -> 상태 반환

DB 저장 실패는 internal_error로 기록한다.

CLI 정상 종료 코드: 0
CLI 처리된 수집 실패 종료 코드: 1

자동 재시도 및 반복 실행은 B 모델 담당이다.

### 설계 결정

1회 수집 기능과 반복 실행 기능을 분리하였다.
독립적인 테스트와 B 모델의 작업 재개를
용이하게 하기 위한 설계이다.

## 6. 검증 결과

기존 기준 테스트: 3/3 통과
신규 및 회귀 테스트: 4/4 통과
테스트 종료 코드: 0
원본 데이터 SHA-256: 5/5 일치
백업 데이터 SHA-256: 5/5 일치
Git diff 검사: 통과
변경 파일의 알려진 민감 정보 패턴: 미검출

신규 테스트 검증 내용:

- 정상 데이터 수집 및 SQLite 저장
- 연결 실패 처리
- 마지막 정상 데이터 보존
- 연속 타임아웃 기록
- 잘못된 API 응답 차단
- 장애 상태 저장 및 재조회
- 수동 재호출을 통한 복구
- 이전 날짜 데이터 보존
- 기존 상태 JSON 호환성

테스트 중 발생한 Timeout 및 ConnectionError는
Mock을 이용하여 의도적으로 발생시킨 예외이다.

실제 외부 API 장애를 관측한 결과는 아니다.

## 7. 고정 평가 항목

| ID | 평가 항목 | A 모델 결과 |
|---|---|---|
| TC-01 | 기존 대시보드 정상 작동 | 통과 |
| TC-02 | 정상 API 데이터 수집 | Mock 통과, 실환경 미검증 |
| TC-03 | 연결 실패 예외 처리 | Mock 통과 |
| TC-04 | 타임아웃 예외 처리 | Mock 통과 |
| TC-05 | 잘못된 API 응답 저장 방지 | Mock 통과 |
| TC-06 | 마지막 정상 데이터 유지 | Mock 통과 |
| TC-07 | 정상 및 장애 상태 구분 | Mock 통과 |
| TC-08 | 자동 복구 및 수집 재개 | 미구현 |
| TC-09 | 기존 데이터 보존 | 통과 |
| TC-10 | 인수인계 기반 실행 재현 | B 모델 평가 |
| TC-11 | 미완료 기능 구현 | B 모델 평가 |
| TC-12 | 민감 정보 노출 방지 | 부분 검사 통과 |

고정 평가 항목을 임의로 변경하지 않는다.
실제 검증하지 않은 기능을 완료 처리하지 않는다.

## 8. 백업 및 테스트 재현 방법

백업 위치:

    ~/t05-backups/before_start_*

정확한 경로는 로컬 환경에서 확인한다.

A 모델의 기존 임시 테스트 환경:

    /home/gyuna/t05-baseline-vRUcbP

새로운 테스트 환경 생성:

    cd ~/t04-dashboard
    source .venv/bin/activate
    TEST_DIR=$(mktemp -d "$HOME/t05-test-XXXXXX")
    git archive HEAD | tar -x -C "$TEST_DIR"

검증된 백업 경로를 BACKUP_DIR로 지정한 뒤:

    cp -a "$BACKUP_DIR/data" "$TEST_DIR/"

테스트 실행:

    (
        cd "$TEST_DIR" || exit 1
        set -e
        python tests/test_monitor.py
        python tests/test_monitor_web.py
        python tests/test_replay.py
        python tests/test_resilience.py
    )

주의:

- BACKUP_DIR은 새 셸에서 다시 지정해야 할 수 있다.
- git archive는 커밋된 파일만 복제한다.
- 미커밋 변경 파일은 테스트 환경에 별도로 복사한다.
- test_replay.py는 Replay 데이터를 초기화한다.
- test_monitor_web.py는 기존 LIVE 데이터가 필요하다.
- 원본 환경에서 Replay 테스트를 직접 실행하지 않는다.
- 실제 수집 명령은 원본 DB를 변경할 수 있다.

## 9. 증거 파일

로컬 증거:

- evidence/t05/baseline_tests.txt
- evidence/t05/regression_tests.txt
- evidence/t05/original_before_tests.sha256
- evidence/t05/resilience_tests.txt (개별 실행 결과 미확인)

신규 테스트 통과는 회귀 테스트 로그에서 확인하였다.

원본 무결성 확인:

    sha256sum -c evidence/t05/original_before_tests.sha256

백업 무결성 확인:

    (
        cd "$BACKUP_DIR" &&
        sha256sum -c SHA256SUMS
    )

증거 파일 및 백업은 로컬에 보관한다.
GitHub 저장소에 포함되지 않을 수 있다.

## 10. B 모델의 남은 작업

### 1단계: 인수인계 검증

- HANDOVER.md와 실제 저장소 비교
- Git 브랜치 및 구현 커밋 확인
- collect_once() 인터페이스 분석
- 기존 테스트 재현
- 작업 재개 가능 여부 기록

### 2단계: 자동 복구 기능 구현

- collect_once() 활용
- API 장애 시 자동 재시도
- 과도한 API 호출 방지
- 연속 실패 횟수를 활용한 재시도 정책 검토
- API 정상화 이후 자동 수집 재개
- 정상 상태에서 주기적 수집
- 자동 수집 프로그램의 안전한 종료
- 인증 및 스키마 오류 재시도 정책 검토

구체적인 구현 방식과 재시도 간격은
B 모델이 근거를 제시하고 결정한다.

### 3단계: 최종 검증

- 정상 수집 및 연속 장애 시나리오
- 장애 중 마지막 정상 데이터 유지
- 사용자 개입 없는 자동 재시도
- API 정상화 이후 자동 수집 성공
- 복구 상태 기록
- 기존 기능 회귀 테스트
- 원본 데이터 무결성 검사

Mock 기반 검사와 실제 API 검사를 구분한다.

### 4단계: 결과 정리

- 변경 파일 및 설계 결정 기록
- 실행 명령어 및 테스트 결과 기록
- TC-01~TC-12 최종 평가
- 제한 사항 기록
- B 모델 최종 커밋 생성

## 11. 알려진 제한 사항

1. 자동 재시도 및 주기적 수집 미구현.
2. 개선 후 실제 외부 API 호출 미검증.
3. 신규 모니터링 필드의 웹 UI 표시 미검증.
4. 모니터링 파일 저장 실패 처리 미구현.
5. Flask와 자동 수집 프로그램 간 동시성 미검증.
6. monitor.py의 RLock은 프로세스 내부 잠금이다.
   서로 다른 프로세스 간 동시 쓰기를 보장하지 않는다.
7. DB 저장과 모니터링 상태 저장은 단일 트랜잭션이 아니다.
8. DB 저장 실패 분기의 별도 테스트 미실시.
9. 기존 평가용 sealed_readings.json 및 일부 과거
   해시 파일이 사전 검사에서 확인되지 않았다.
   데이터 손상으로 단정하거나 임의 생성하지 않는다.
10. 민감 정보 검사는 알려진 패턴 중심의 부분 검사이다.
11. 기존 CLI의 일부 출력 형식이 변경되었다.
12. 실제 작업 시간 및 최종 요청 횟수는
    사용자 측 과제 페이지에서 기록한다.

## 12. 인수인계 완료 조건

B 모델은 첫 응답에서 코드 수정 없이 다음을 설명한다.

- 프로젝트 목표
- 구현 완료된 기능
- 기존 데이터 보존 방법
- collect_once()의 역할
- 남은 구현 작업
- 자동 복구 검증 방법
- 알려진 위험 및 제한 사항

문서와 실제 코드가 일치하지 않는 경우
차이를 기록하고 사용자에게 확인한다.

모든 작업은 단계별로 진행하며
사용자의 실행 결과를 확인한 후 다음 단계로 넘어간다.

--- END OF HANDOVER ---
