"""Regression checks for calibration stability under late rehearsal records.

Run from backend/: python -m unittest discover -s tests -t .
"""
import random
import unittest

from src.business.demo import rows as demo_rows
from src.business.model import calculate


def candidate(case_id, camera, ack, retry):
    return {"case_id": case_id, "cohort": "candidate", "setup": "fixed-rail",
            "performance": "MAT-NEW", "scan_count": 35,
            "camera_p90_ms": camera, "ack_p90_ms": ack, "retry_count": retry}


def new_show(seed, name, abnormal=False):
    rng = random.Random(seed)
    rows = []
    for slot in range(9):
        scans = rng.randint(22, 48)
        shade = slot % 3
        if abnormal:
            camera, ack, share = 2600 + rng.gauss(0, 50), 1850 + rng.gauss(0, 50), 0.58
        else:
            camera = 360 + 27 * shade + rng.gauss(0, 24)
            ack = 190 + 25 * (slot % 2) + rng.gauss(0, 19)
            share = .07 + .043 * shade + rng.gauss(0, .027)
        rows.append({"case_id": f"NS-{name}-{seed}-{slot}", "cohort": "history",
                     "setup": "fixed-rail", "performance": name, "scan_count": scans,
                     "camera_p90_ms": round(camera, 2), "ack_p90_ms": round(ack, 2),
                     "retry_count": max(0, min(scans, round(scans * share)))})
    return rows


def appended_windows(seed, shows, each=4):
    rng = random.Random(seed)
    rows = []
    for show in shows:
        for index in range(each):
            scans = rng.randint(22, 48)
            shade = rng.randrange(3)
            rows.append({"case_id": f"AW-{show}-{seed}-{index}", "cohort": "history",
                         "setup": "fixed-rail", "performance": show, "scan_count": scans,
                         "camera_p90_ms": round(360 + 27 * shade + rng.gauss(0, 24), 2),
                         "ack_p90_ms": round(190 + 25 * (index % 2) + rng.gauss(0, 19), 2),
                         "retry_count": max(0, min(scans, round(scans * (.07 + .043 * shade))))})
    return rows


def actions(rows):
    result = calculate(rows, {})
    return {item["case_id"]: item["action"] for item in result["items"]}, result["metrics"]


def baselines(metrics):
    return {entry["setup"]: entry for entry in metrics["baselines"]}


class CalibrationStabilityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = demo_rows() + [candidate("FIXED", 505, 260, 6),
                                  candidate("C1", 1120, 205, 15),
                                  candidate("C2", 566, 321, 5)]
        cls.reference, cls.metrics = actions(cls.base)

    def assertUnchanged(self, added, label):
        actual, metrics = actions(self.base + added)
        for case_id, action in self.reference.items():
            self.assertEqual(actual[case_id], action, f"{label}: {case_id} changed disposition")
        return actual, metrics

    def test_late_fitting_and_calibration_shows_keep_existing_dispositions(self):
        from src.business.windows import _show_digest
        fold_zero = next(f"M-{i:02d}" for i in range(9, 40) if _show_digest(f"M-{i:02d}")[0] % 3 == 0)
        for seed in range(20):
            self.assertUnchanged(new_show(seed, "M-09") + new_show(seed + 100, "M-10"),
                                 f"fitting shows seed {seed}")
            self.assertUnchanged(new_show(seed, fold_zero), f"calibration show seed {seed}")

    def test_late_windows_on_existing_show_keep_existing_dispositions(self):
        for seed in range(20):
            self.assertUnchanged(appended_windows(seed, ["M-01", "M-07", "M-08"]),
                                 f"calibration windows seed {seed}")
            self.assertUnchanged(appended_windows(seed, ["M-00", "M-03"]),
                                 f"fitting windows seed {seed}")

    def test_abnormal_late_show_is_excluded_and_anomalies_stay_flagged(self):
        for seed in range(10):
            actual, metrics = self.assertUnchanged(
                new_show(seed, "M-13", abnormal=True) + new_show(seed + 100, "M-17", abnormal=True),
                f"abnormal shows seed {seed}")
            self.assertTrue(baselines(metrics)["fixed-rail"]["excluded_shows"])
            self.assertNotEqual(actual["C1"], "常规现场巡看")
            self.assertNotEqual(actual["C2"], "常规现场巡看")

    def test_clean_baseline_has_no_excluded_shows(self):
        self.assertEqual(baselines(self.metrics)["fixed-rail"]["excluded_shows"], [])
        self.assertGreaterEqual(baselines(self.metrics)["fixed-rail"]["calibration_shows"], 3)


if __name__ == "__main__":
    unittest.main()
