from collections import defaultdict
from hashlib import sha256

CALIBRATION_SALT = "paperboat-calibration-v1"
CALIBRATION_FOLDS = 3
MIN_FIT_WINDOWS = 24
MIN_CALIBRATION_WINDOWS = 12


def validate(row):
    scans, retries = row["scan_count"], row["retry_count"]
    if not (0 < scans <= 100_000 and scans == int(scans) and 0 <= retries <= scans and retries == int(retries)):
        raise ValueError(f"{row['case_id']} 扫描和重试须为整数，重试数不得超过扫描数")
    if not (1 <= row["camera_p90_ms"] <= 60_000 and 1 <= row["ack_p90_ms"] <= 60_000):
        raise ValueError(f"{row['case_id']} 延迟超出 1 至 60,000 毫秒量程")


def measurements(row):
    return [row["camera_p90_ms"], row["ack_p90_ms"], row["retry_count"] / row["scan_count"]]


def split_rows(rows, min_scans):
    candidates, references = [], defaultdict(list)
    for row in sorted(rows, key=lambda record: record["case_id"]):
        validate(row)
        if row["cohort"] == "candidate":
            candidates.append(row)
        elif row["scan_count"] >= min_scans:
            references[row["setup"]].append(row)
    for setup, history in references.items():
        candidate_shows = {row["performance"] for row in candidates if row["setup"] == setup}
        references[setup] = [row for row in history if row["performance"] not in candidate_shows]
    return candidates, references


def _show_digest(show):
    # Fold membership depends only on the show name, never on how many other
    # shows happen to be in the file or on their sort position. Appending late
    # rehearsal records therefore cannot reshuffle the existing calibration set.
    return sha256(f"{CALIBRATION_SALT}:{show}".encode("utf-8")).digest()


def partition(rows):
    """Split reference rows into fitting and calibration shows deterministically.

    Returns (fitting_rows, calibration_rows). Shows are assigned to a fold by a
    salted hash of their name, so adding another independent show keeps every
    previously assigned show in the same fold. Missing folds are topped up in
    digest order only when the configured minimum sample sizes require it.
    """
    shows, by_show = [], defaultdict(list)
    for row in rows:
        by_show[row["performance"]].append(row)
    shows = sorted(by_show, key=lambda show: (_show_digest(show), show))
    if len(shows) < 5:
        return [], []
    calibration = {show for show in shows if _show_digest(show)[0] % CALIBRATION_FOLDS == 0}
    if not calibration:
        calibration = {shows[0]}

    def count(selected):
        return sum(len(by_show[show]) for show in selected)

    for show in shows:
        if count(calibration) >= MIN_CALIBRATION_WINDOWS:
            break
        if show in calibration:
            continue
        if count(set(shows) - calibration - {show}) < MIN_FIT_WINDOWS:
            continue
        calibration.add(show)
    while count(calibration) < MIN_CALIBRATION_WINDOWS and set(shows) - calibration:
        calibration.add(next(show for show in shows if show not in calibration))
    while count(set(shows) - calibration) < MIN_FIT_WINDOWS and len(calibration) > 1:
        calibration.discard(max(calibration, key=lambda show: (_show_digest(show), show)))
    if count(calibration) < MIN_CALIBRATION_WINDOWS or count(set(shows) - calibration) < MIN_FIT_WINDOWS:
        return [], []
    return (
        [row for row in rows if row["performance"] not in calibration],
        [row for row in rows if row["performance"] in calibration],
    )
