from dataclasses import dataclass
from collections import defaultdict

import numpy as np
from sklearn.neighbors import LocalOutlierFactor
from sklearn.preprocessing import RobustScaler

from .windows import (
    MIN_CALIBRATION_WINDOWS, MIN_FIT_WINDOWS, measurements, partition,
)

FEATURE_NAMES = ("camera_p90_ms", "ack_p90_ms", "retry_share")
# The scanner reports in milliseconds and retry counts are whole numbers, so
# scales below these bounds would only amplify measurement noise.
SCALE_FLOOR = np.array([10.0, 10.0, 0.015])
QUARANTINE_Z = 8.0


@dataclass
class Baseline:
    scaler: RobustScaler
    estimator: LocalOutlierFactor
    threshold: float
    detail: dict

    def score(self, row):
        transformed = self.scaler.transform([measurements(row)])
        return float(self.estimator.score_samples(transformed)[0]), transformed[0]


def _show_medians(rows):
    windows = defaultdict(list)
    for row in rows:
        windows[row["performance"]].append(measurements(row))
    return {show: np.median(np.array(values), axis=0) for show, values in windows.items()}


def _quarantine(rows):
    """Drop independent shows whose window medians sit far outside the cohort.

    The gate is computed from the median and MAD *between* show medians, so one
    badly recorded rehearsal cannot drag the reference span and erase the
    evidence of every other window. Isolated abnormal shows stay reportable by
    name instead of silently defining the baseline.
    """
    medians = _show_medians(rows)
    shows = sorted(medians)
    if len(shows) < 5:
        return rows, []
    matrix = np.array([medians[show] for show in shows])
    center = np.median(matrix, axis=0)
    deviation = np.abs(matrix - center)
    spread = np.maximum(np.median(deviation, axis=0) * 1.4826, SCALE_FLOOR)
    excess = deviation / spread
    excluded = {shows[index] for index in range(len(shows)) if excess[index].max() > QUARANTINE_Z}
    kept = [row for row in rows if row["performance"] not in excluded]
    return kept, sorted(excluded)


def fit_baseline(rows, tail_fraction):
    rows, excluded_shows = _quarantine(rows)
    fitting, calibration = partition(rows)
    if len(fitting) < MIN_FIT_WINDOWS or len(calibration) < MIN_CALIBRATION_WINDOWS:
        return None
    train = np.array([measurements(row) for row in fitting])
    validate = np.array([measurements(row) for row in calibration])
    # Reference medians and spans are taken from per-show medians of the held-out
    # calibration shows, one point per independent show. The fitting shows only
    # build the local-density model. This keeps each show's weight constant, so
    # late 5-minute records appended to an existing show cannot move the decision
    # scale of an already scored window just by changing the window count.
    show_points = np.array(list(_show_medians(calibration).values()))
    scaler = RobustScaler(quantile_range=(10, 90)).fit(show_points)
    scaler.scale_ = np.maximum(scaler.scale_, SCALE_FLOOR)
    estimator = LocalOutlierFactor(n_neighbors=min(12, len(fitting) - 1), novelty=True, n_jobs=1)
    estimator.fit(scaler.transform(train))
    calibration_scores, calibration_shows = [], defaultdict(list)
    per_row = estimator.score_samples(scaler.transform(validate))
    for row, score in zip(calibration, per_row):
        calibration_shows[row["performance"]].append(float(score))
    # Pooling windows directly would let a verbose show dominate the cutoff.
    # Take one tail quantile per independent show, then the median across shows.
    per_show_cutoffs = sorted(
        float(np.quantile(values, tail_fraction)) for values in calibration_shows.values()
    )
    midpoint = len(per_show_cutoffs) // 2
    if len(per_show_cutoffs) % 2:
        threshold = per_show_cutoffs[midpoint]
    else:
        threshold = (per_show_cutoffs[midpoint - 1] + per_show_cutoffs[midpoint]) / 2
    return Baseline(scaler, estimator, threshold, {
        "fit_windows": len(fitting),
        "calibration_windows": len(calibration),
        "calibration_shows": len(calibration_shows),
        "score_cutoff": round(threshold, 4),
        "reference_medians": {field: round(float(scaler.center_[index]), 4)
                              for index, field in enumerate(FEATURE_NAMES)},
        "excluded_shows": excluded_shows,
    })
