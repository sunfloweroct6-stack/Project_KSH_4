import hmac
import os

from flask import (
    Flask,
    abort,
    render_template,
    redirect,
    url_for,
    jsonify,
    request,
)

import collect_live

from live_adapter import fetch_live_reading

from database import (
    save_reading,
    get_history,
)

from historical_adapter import (
    fetch_historical_weather,
    save_historical_weather,
    load_historical_weather,
)

from monitor import (
    classify_error,
    load_status,
    save_status,
)

from comparison import compare_readings

app = Flask(__name__)


@app.get("/")
def index():
    history = get_history("live")
    latest = history[0] if history else None

    return render_template(
        "index.html",
        latest=latest,
        history=history,
        total=len(history),
        live_status=load_status("live"),
        historical_status=load_status("historical"),
        comparison=compare_readings(history),
        error=request.args.get("error"),
        historical_error=request.args.get(
            "historical_error"
        ),
    )


@app.post("/refresh")
def refresh():
    try:
        raw_data, reading = fetch_live_reading()
        save_reading(reading, "live")
        save_status("live", "none")

    except Exception as error:
        save_status("live", classify_error(error))
        app.logger.exception("Live refresh failed")

        return redirect(
            url_for("index", error="refresh_failed")
        )

    return redirect(url_for("index"))


@app.post("/api/collect")
def api_collect():
    """
    Trigger one collection (used by an external scheduler).

    Disabled (404) unless T05_COLLECT_TOKEN is configured on the server.
    The caller must send the same value in the X-Collect-Token header.
    Failures never overwrite stored readings (collect_once guarantee).
    """

    secret = os.environ.get("T05_COLLECT_TOKEN", "")

    if not secret:
        abort(404)

    supplied = request.headers.get("X-Collect-Token", "")

    if not hmac.compare_digest(
        supplied.encode("utf-8"),
        secret.encode("utf-8"),
    ):
        abort(401)

    state = collect_live.collect_once()

    return jsonify({
        "ok": state.get("error_code") == "none",
        "error_code": state.get("error_code"),
        "freshness": state.get("freshness"),
        "consecutive_failures": state.get("consecutive_failures", 0),
        "total_failures": state.get("total_failures", 0),
        "recovery_count": state.get("recovery_count", 0),
        "last_success": state.get("last_success"),
    })


@app.get("/api/live/history")
def live_history():
    history = get_history("live")

    return jsonify({
        "mode": "live",
        "count": len(history),
        "readings": history,
    })


@app.get("/api/historical")
def historical_history():
    data = load_historical_weather()

    if data is None:
        return jsonify({
            "error": "no_historical_data"
        }), 404

    return jsonify(data)


@app.post("/historical/refresh")
def historical_refresh():
    try:
        data = fetch_historical_weather()
        save_historical_weather(data)
        save_status("historical", "none")

    except Exception as error:
        save_status("historical", classify_error(error))
        app.logger.exception(
            "Historical refresh failed"
        )

        return redirect(
            url_for(
                "index",
                historical_error="refresh_failed",
            ) + "#historical"
        )

    return redirect(
        url_for("index") + "#historical"
    )



from threading import RLock

from replay_engine import (
    FIXTURES,
    get_snapshot,
    run_fixture,
    reset_replay,
)

replay_lock = RLock()


@app.get("/replay")
def replay_page():
    with replay_lock:
        state = get_snapshot()

    return render_template(
        "replay.html",
        state=state,
        error=request.args.get("error"),
    )


@app.get("/api/replay/state")
def replay_state():
    with replay_lock:
        return jsonify(get_snapshot())


@app.post("/replay/run")
def replay_run():
    fixture_id = request.form.get("fixture_id", "")

    if fixture_id not in FIXTURES:
        return redirect(
            url_for("replay_page", error="invalid_fixture")
        )

    with replay_lock:
        run_fixture(fixture_id)

    return redirect(url_for("replay_page"))


@app.post("/replay/reset")
def replay_reset():
    with replay_lock:
        reset_replay()

    return redirect(url_for("replay_page"))


@app.post("/replay/retry")
def replay_retry():
    with replay_lock:
        state = get_snapshot()

        if (
            not state["status"]
            or state["status"]["freshness"] != "stale"
            or state["stored_value"] != 105
            or state["row_count"] != 1
        ):
            return redirect(
                url_for("replay_page", error="retry_not_ready")
            )

        run_fixture("T04-RECOVER-D2")

    return redirect(url_for("replay_page"))



@app.get("/api/monitor/status")
def monitor_status():
    history = get_history("live")

    return jsonify({
        "live": load_status("live"),
        "historical": load_status("historical"),
        "comparison": compare_readings(history),
    })



from evaluation import load_evaluation


@app.get("/evaluation")
def evaluation_page():
    try:
        data = load_evaluation()
    except (OSError, ValueError, KeyError):
        return "평가용 기록을 확인할 수 없습니다.", 503

    return render_template(
        "evaluation.html",
        data=data,
    )


@app.get("/api/evaluation")
def evaluation_api():
    try:
        return jsonify(load_evaluation())
    except (OSError, ValueError, KeyError):
        return jsonify({
            "error": "evaluation_unavailable"
        }), 503


if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=5000,
        debug=False,
    )
