from decimal import Decimal


def compare_readings(history):

    result = {
        "state": "insufficient",
        "direction": None,
        "magnitude": None,
        "unit": None,
        "previous_date": None,
    }

    if not history:
        return result

    latest = history[0]

    previous = next(
        (
            row for row in history
            if (
                row["signal_id"] == latest["signal_id"]
                and row["record_date"] < latest["record_date"]
            )
        ),
        None,
    )

    if previous is None:
        return result

    if previous["unit"] != latest["unit"]:
        result["state"] = "unit_mismatch"
        return result

    difference = (
        Decimal(str(latest["normalized_value"]))
        - Decimal(str(previous["normalized_value"]))
    )

    if difference > 0:
        direction = "increase"
    elif difference < 0:
        direction = "decrease"
    else:
        direction = "unchanged"

    result.update({
        "state": "comparable",
        "direction": direction,
        "magnitude": float(abs(difference)),
        "unit": latest["unit"],
        "previous_date": previous["record_date"],
    })

    return result
