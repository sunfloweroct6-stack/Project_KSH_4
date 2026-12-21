# PythonAnywhere 배포 가이드 (T05 날씨 데이터 자동 복구 대시보드)

무료 계정에는 상시 실행 작업이 없어서, 수집은 GitHub Actions가 주기적으로
`/api/collect`를 호출하는 방식으로 자동화합니다. 재시도와 복구는 호출하는 쪽
(`scripts/remote_collect.py`)과 서버(`collect_once`, `monitor.py`)가 나눠서 합니다.

## 구조

| 요소 | 위치 |
|---|---|
| 웹 앱 (Flask) | PythonAnywhere Web 탭, `app.py` |
| 데이터 (SQLite, 상태 JSON) | `~/t04-dashboard/data/` (Git 밖, 계정에 보존) |
| 수집 트리거 | GitHub Actions `Scheduled collection` (6시간마다, 수동 실행 가능) |
| 재시도 | 실패 시 30초부터 2배씩 증가(상한 15분), 최대 45분. 인증·스키마 오류는 30분 간격 |
| 비밀값 | 서버: WSGI 파일의 환경변수 / GitHub: Actions secret. 저장소에는 없음 |

## 1. 토큰 만들기 (PC 터미널, 화면에 남기지 않기)

```bash
openssl rand -hex 24
```

출력된 값을 안전한 곳에 복사합니다. 이 대화나 저장소에 붙여넣지 마세요.

## 2. PythonAnywhere에 토큰 설정

Web 탭 → WSGI configuration file을 열고 `import`보다 **위쪽**에 한 줄을 추가합니다.

```python
import os
os.environ["T05_COLLECT_TOKEN"] = "여기에-토큰"
```

저장 후 Web 탭에서 **Reload**. 토큰을 설정하기 전에는 `/api/collect`가 404로 꺼져 있습니다.

## 3. GitHub에 같은 토큰 등록

저장소 → Settings → Secrets and variables → Actions → New repository secret
이름 `T05_COLLECT_TOKEN`, 값은 위 토큰.

## 4. 수동 실행으로 확인

저장소 → Actions → Scheduled collection → Run workflow.
로그에 `collect result=none`이 나오고 성공으로 끝나면 연결된 것입니다.
토큰이 틀리면 `endpoint refused (HTTP 401)`로 즉시 실패합니다.

## 5. 확인과 운영

```bash
curl -s https://gyuna.pythonanywhere.com/api/monitor/status | python -m json.tool | head -30
```

- `last_success`가 갱신되고 `/api/live/history`의 `fetched_at`이 바뀝니다.
- 무료 웹 앱은 약 1개월마다 Web 탭에서 **Run until ...** 버튼으로 연장해야 합니다.
- GitHub는 활동이 60일 없으면 공개 저장소의 예약 실행을 끌 수 있습니다.
  종종 커밋하거나 Actions 탭에서 다시 켜세요.
- 예약 작업이 있는 계정이라면 대신 Tasks 탭에서 하루 1회
  `cd ~/t04-dashboard && .venv/bin/python auto_collect.py --until-success --max-runtime 5400`
  을 등록할 수 있습니다(실패 시 종료 코드 4).

## 알려진 한계

- GitHub 예약 실행은 몇 분에서 수십 분 늦을 수 있고 정시를 보장하지 않습니다.
- 수집은 GitHub와 PythonAnywhere 양쪽이 동작해야 합니다. 둘 중 하나가 막히면 그만큼 건너뜁니다.
- `freshness`는 마지막 시도의 성공 여부만 반영합니다. 수집이 중단되어 오래 조회가 없어도
  자동으로 `stale`이 되지 않으므로, 마지막 정상 조회 시각을 함께 보세요.
- 실제 GitHub Actions 실행과 PythonAnywhere 반영은 작성 환경에서 검증하지 못했습니다.
