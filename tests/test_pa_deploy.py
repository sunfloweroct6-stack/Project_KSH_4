import io
import os
import sys
import tempfile

from contextlib import redirect_stdout
from pathlib import Path
from threading import Event
from unittest.mock import patch, MagicMock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import requests
import monitor
import database
import collect_live
import auto_collect
import remote_collect
import app as app_module

from auto_collect import Policy

TOKEN = "unit-test-secret-9f3a"


def reading(day=17, value=5.0):
    return {
        "signal_id": "seoul-temperature",
        "normalized_value": value,
        "unit": "°C",
        "source_name": "Open-Meteo",
        "source_url": "https://api.open-meteo.com/v1/forecast",
        "source_time": f"2026-12-{day:02d}T12:00:00+09:00",
        "fetched_at": f"2026-12-{day:02d}T12:01:00+09:00",
        "record_timezone": "Asia/Seoul",
        "record_date": f"2026-12-{day:02d}",
    }


class Script:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    def __call__(self):
        self.calls += 1
        outcome = self.outcomes.pop(0)

        if isinstance(outcome, BaseException):
            raise outcome

        return {}, outcome


def fake_response(status=200, body=None):
    response = MagicMock()
    response.status_code = status
    response.json.return_value = body or {}
    return response


def ok_body(**extra):
    body = {
        "ok": True, "error_code": "none", "consecutive_failures": 0,
        "recovery_count": 1, "last_success": "2026-12-21T09:00:00+09:00",
    }
    body.update(extra)
    return body


def fail_body(code="timeout", failures=1):
    return {
        "ok": False, "error_code": code, "consecutive_failures": failures,
        "recovery_count": 0, "last_success": None,
    }


def run_tests():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)

        with patch.object(
            monitor, "STATUS_DIR", root / "monitor"
        ), patch.dict(
            database.DB_PATHS,
            {"live": root / "live.db", "replay": root / "replay.db"},
        ), patch.object(
            requests, "get",
            side_effect=AssertionError("real network call"),
        ), patch.object(
            requests, "post",
            side_effect=AssertionError("real network call"),
        ):

            client = app_module.app.test_client()
            clean = {
                k: v for k, v in os.environ.items()
                if k != "T05_COLLECT_TOKEN"
            }

            print("===== /api/collect ENDPOINT =====")

            with patch.dict(os.environ, clean, clear=True):
                assert client.post("/api/collect").status_code == 404
                assert client.post(
                    "/api/collect",
                    headers={"X-Collect-Token": "anything"},
                ).status_code == 404

            print("[PASS] Disabled (404) until a token is configured")

            with patch.dict(
                os.environ, {**clean, "T05_COLLECT_TOKEN": TOKEN},
                clear=True,
            ):
                assert client.post("/api/collect").status_code == 401
                assert client.post(
                    "/api/collect",
                    headers={"X-Collect-Token": "wrong"},
                ).status_code == 401
                assert client.post(
                    "/api/collect?token=" + TOKEN
                ).status_code == 401
                assert client.get("/api/collect").status_code == 405
                assert database.get_history("live") == []

                print("[PASS] Missing, wrong and query-string tokens refused")

                with patch.object(
                    collect_live, "fetch_live_reading",
                    return_value=({}, reading(16, 4.9)),
                ):
                    response = client.post(
                        "/api/collect",
                        headers={"X-Collect-Token": TOKEN},
                    )

                body = response.get_json()
                assert response.status_code == 200 and body["ok"] is True
                assert body["error_code"] == "none"
                assert TOKEN not in response.get_data(as_text=True)
                assert len(database.get_history("live")) == 1

                print("[PASS] Valid token collects one reading; no secret echoed")

                before = database.get_history("live")

                with patch.object(
                    collect_live, "fetch_live_reading",
                    side_effect=requests.exceptions.Timeout(),
                ):
                    response = client.post(
                        "/api/collect",
                        headers={"X-Collect-Token": TOKEN},
                    )

                body = response.get_json()
                assert response.status_code == 200 and body["ok"] is False
                assert body["error_code"] == "timeout"
                assert body["consecutive_failures"] == 1
                assert database.get_history("live") == before

                print("[PASS] Failure reported as JSON; stored data untouched")

                with patch.object(
                    collect_live, "fetch_live_reading",
                    return_value=({}, reading(17, 5.5)),
                ):
                    body = client.post(
                        "/api/collect",
                        headers={"X-Collect-Token": TOKEN},
                    ).get_json()

                assert body["ok"] and body["recovery_count"] == 1
                assert len(database.get_history("live")) == 2

                print("[PASS] Next success recovers and adds the new day")

            print("\n===== DASHBOARD PAGE =====")

            with patch.dict(os.environ, clean, clear=True):
                page = client.get("/").get_data(as_text=True)

            for text in (
                "T05 날씨 데이터 자동 복구 대시보드",
                "Weather Data Resilience Dashboard",
                "연속 실패", "누적 실패", "복구 횟수", "장애 시작",
            ):
                assert text in page, text

            assert "<form" in page

            print("[PASS] New title, resilience fields and buttons present")

            print("\n===== auto_collect --until-success =====")

            stop = Event()
            waits = []

            def wait(seconds):
                waits.append(seconds)
                return False

            script = Script([
                requests.exceptions.Timeout(),
                requests.exceptions.ConnectionError(),
                reading(17, 6.0),
                reading(17, 7.0),
            ])

            monitor.save_status("live", "none")

            with patch.object(
                collect_live, "fetch_live_reading", script
            ), patch.object(
                auto_collect, "startup_delay",
                side_effect=AssertionError("must not wait at start"),
            ):
                attempts, code = auto_collect.run_detailed(
                    policy=Policy(jitter=0), stop=stop, wait=wait,
                    until_success=True,
                )

            assert (attempts, code) == (3, "none"), (attempts, code)
            assert script.calls == 3 and len(waits) == 2

            print("[PASS] Stops after the first success, no startup delay")

            ticks = {"now": 0.0}

            def fake_clock():
                return ticks["now"]

            def wait_advance(seconds):
                ticks["now"] += seconds
                return False

            script = Script([requests.exceptions.Timeout()] * 20)

            with patch.object(
                collect_live, "fetch_live_reading", script
            ):
                attempts, code = auto_collect.run_detailed(
                    policy=Policy(jitter=0), stop=Event(),
                    wait=wait_advance, until_success=True,
                    max_runtime=300, clock=fake_clock,
                )

            assert code != "none" and ticks["now"] <= 300, ticks
            assert attempts >= 3

            print("[PASS] Gives up before exceeding --max-runtime:",
                  f"{attempts} attempts, {ticks['now']:.0f}s")

            with patch.object(
                auto_collect, "run_detailed",
                return_value=(3, "timeout"),
            ), patch.object(
                auto_collect, "SingleInstance"
            ):
                status = auto_collect.main(
                    ["--until-success", "--max-runtime", "600"]
                )

            assert status == auto_collect.EXIT_NOT_RECOVERED == 4

            print("[PASS] Exit code 4 when still failing")

        print("\n===== remote_collect (scheduler client) =====")

        env = {
            "T05_COLLECT_URL": "https://example.invalid",
            "T05_COLLECT_TOKEN": TOKEN,
        }

        def run_client(responses, **kwargs):
            sleeps = []
            buffer = io.StringIO()
            queue = list(responses)

            def post(url, headers=None, timeout=None):
                assert url == "https://example.invalid/api/collect"
                assert headers == {"X-Collect-Token": TOKEN}
                item = queue.pop(0)

                if isinstance(item, BaseException):
                    raise item

                return item

            ticks = {"now": 0.0}

            def sleep(seconds):
                sleeps.append(seconds)
                ticks["now"] += seconds

            with patch.object(
                requests, "post", side_effect=post
            ), redirect_stdout(buffer):
                status = remote_collect.main(
                    env={**env, **kwargs.get("env", {})},
                    sleep=sleep,
                    clock=lambda: ticks["now"],
                )

            return status, sleeps, buffer.getvalue()

        status, sleeps, output = run_client([fake_response(200, ok_body())])
        assert status == 0 and sleeps == []
        assert TOKEN not in output

        print("[PASS] Immediate success, token never printed")

        status, sleeps, output = run_client([
            requests.exceptions.ConnectionError(),
            fake_response(200, fail_body("timeout", 1)),
            fake_response(200, fail_body("timeout", 2)),
            fake_response(200, ok_body()),
        ])
        assert status == 0, output
        assert len(sleeps) == 3
        assert 24 <= sleeps[0] <= 36, sleeps
        assert sleeps[1] > sleeps[0] * 1.2, sleeps
        assert TOKEN not in output

        print("[PASS] Retries with growing back-off, then recovers:",
              [round(s) for s in sleeps])

        status, sleeps, output = run_client([fake_response(401)])
        assert status == 2 and sleeps == []

        status, sleeps, output = run_client([fake_response(404)])
        assert status == 2 and sleeps == []

        print("[PASS] Bad token or disabled endpoint stops at once (exit 2)")

        status, sleeps, output = run_client(
            [fake_response(200, fail_body("timeout", n)) for n in range(1, 40)],
            env={"T05_COLLECT_MAX_MINUTES": "10"},
        )
        assert status == 1 and sum(sleeps) <= 600, (status, sum(sleeps))

        print("[PASS] Gives up inside the time budget (exit 1):",
              f"{len(sleeps) + 1} attempts, {sum(sleeps):.0f}s")

        status, sleeps, output = run_client([
            fake_response(200, fail_body("auth", 1)),
            fake_response(200, fail_body("auth", 2)),
        ], env={"T05_COLLECT_MAX_MINUTES": "50"})
        assert 1500 <= sleeps[0] <= 2200, sleeps

        print("[PASS] auth errors probe slowly instead of hammering")

        with redirect_stdout(io.StringIO()):
            assert remote_collect.main(env={}) == 2
            assert remote_collect.main(env={
                "T05_COLLECT_URL": "http://insecure.invalid",
                "T05_COLLECT_TOKEN": TOKEN,
            }) == 2

        print("[PASS] Missing config or plain http refused")

    print("\n===== WORKFLOW AND REPOSITORY SAFETY =====")

    workflow = (ROOT / ".github/workflows/collect.yml").read_text()

    assert "${{ secrets.T05_COLLECT_TOKEN }}" in workflow
    assert "contents: read" in workflow
    assert "workflow_dispatch" in workflow and "schedule" in workflow
    assert TOKEN not in workflow

    print("[PASS] Workflow uses a secret, read-only permissions")

    for name in (
        "app.py", "auto_collect.py", "scripts/remote_collect.py",
        ".github/workflows/collect.yml", "DEPLOY_PYTHONANYWHERE.md",
    ):
        text = (ROOT / name).read_text()

        for marker in ("ghp_", "github_pat_", "BEGIN PRIVATE", "sk-ant"):
            assert marker not in text, (name, marker)

    print("[PASS] No credential markers in the new files")

    print("\n[SUCCESS] All PythonAnywhere deployment tests passed.")


if __name__ == "__main__":
    run_tests()
