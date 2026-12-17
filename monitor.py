import json
import os

from contextlib import contextmanager
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from threading import RLock

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX platforms
    fcntl = None

import requests

from jsonschema import ValidationError


BASE_DIR = Path(__file__).resolve().parent
STATUS_DIR = BASE_DIR / "data" / "monitor"

KST = ZoneInfo("Asia/Seoul")

LOCK = RLock()

CHANNELS = ("live", "historical")

ERROR_MESSAGES = {
    "none": "정상적으로 데이터를 조회했습니다.",
    "timeout": "API 응답 시간이 초과되었습니다.",
    "auth": "API 접근 권한이 거부되었습니다.",
    "rate_limit": "API 호출 한도를 초과했습니다.",
    "offline": "외부 서버에 연결할 수 없습니다.",
    "schema_error": "응답 데이터 구조가 올바르지 않습니다.",
    "http_error": "외부 서버가 오류를 반환했습니다.",
    "internal_error": "내부 처리 중 오류가 발생했습니다.",
}



RESILIENCE_DEFAULTS = {
    "consecutive_failures": 0,
    "total_failures": 0,
    "outage_started_at": None,
    "last_failure": None,
    "last_recovery": None,
    "recovery_count": 0,
}


def classify_error(error):

    if isinstance(error, requests.exceptions.Timeout):
        return "timeout"

    if isinstance(error, requests.exceptions.HTTPError):

        response = error.response

        status = (
            response.status_code
            if response is not None
            else None
        )

        if status in (401, 403):
            return "auth"

        if status == 429:
            return "rate_limit"

        return "http_error"

    if isinstance(
        error,
        requests.exceptions.ConnectionError
    ):
        return "offline"

    if isinstance(error, (
        ValidationError,
        ValueError,
        TypeError,
        KeyError,
    )):
        return "schema_error"

    return "internal_error"


@contextmanager
def file_lock(name):
    """
    Cross-process exclusive lock (POSIX flock).

    RLock only protects threads of one process; Flask and the
    auto collector are separate processes sharing the same files.
    The lock is released automatically if the holder dies.
    """

    if fcntl is None:
        yield
        return

    STATUS_DIR.mkdir(parents=True, exist_ok=True)

    with open(STATUS_DIR / f"{name}.lock", "a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)

        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def status_path(channel):

    if channel not in CHANNELS:
        raise ValueError("Invalid monitor channel")

    return STATUS_DIR / f"{channel}.json"


def load_status(channel):

    path = status_path(channel)

    with LOCK:

        if not path.exists():
            return {
                **RESILIENCE_DEFAULTS,
                "channel": channel,
                "freshness": "unknown",
                "error_code": None,
                "last_attempt": None,
                "last_success": None,
                "message": "아직 모니터링 기록이 없습니다.",
            }

        return {
            **RESILIENCE_DEFAULTS,
            **json.loads(
                path.read_text(encoding="utf-8")
            ),
        }


def save_status(channel, error_code="none"):

    status_path(channel)  # validate channel before locking

    with LOCK, file_lock(channel):

        state = load_status(channel)

        now = datetime.now(KST).isoformat()

        state["last_attempt"] = now
        state["error_code"] = error_code

        state["message"] = ERROR_MESSAGES.get(
            error_code,
            "알 수 없는 오류",
        )

        if error_code == "none":

            if state["freshness"] == "stale":
                state["last_recovery"] = now
                state["recovery_count"] += 1

            state["freshness"] = "fresh"
            state["last_success"] = now
            state["consecutive_failures"] = 0
            state["outage_started_at"] = None

        else:

            state["freshness"] = "stale"

            if state["outage_started_at"] is None:
                state["outage_started_at"] = now

            state["consecutive_failures"] += 1
            state["total_failures"] += 1
            state["last_failure"] = now

        path = status_path(channel)

        path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        temporary = path.with_suffix(f".{os.getpid()}.tmp")

        try:
            temporary.write_text(
                json.dumps(
                    state,
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )

            temporary.replace(path)

        finally:
            temporary.unlink(missing_ok=True)

        return state
