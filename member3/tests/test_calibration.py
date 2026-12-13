"""Regression tests for held-out calibration, metrics, hard negatives and preview mode."""
import copy
import json
from pathlib import Path

import numpy as np
import pytest

from voice_quality.calibration import check_split, claims, curve, fit, load_preview, measure, trials, verdict
from voice_quality.cli import main
from voice_quality.scoring import Thresholds, score_identity


def rows():
    return [*claims("calibration", "a", "s1", {"s1": .8, "s2": .35}),
            *claims("calibration", "b", "s2", {"s1": .1, "s2": .7}),
            *claims("calibration", "x", "outside", {"s1": .4, "s2": .3})]


def manifest():
    return [dict(path=s+key, speaker=s+key[0], role=role, split=s,
                 sha256=s+key, text_hash=s+key) for s in ["calibration", "test"]
            for key, role in [("a1", "reference"), ("a2", "probe"), ("b1", "reference"),
                              ("b2", "probe"), ("c1", "outsider")]]


def test_thresholds_from_calibration_midpoints_only():
    data = rows()
    limits = fit(data)
    assert limits.self_min == pytest.approx(.55)
    assert limits.margin_min == pytest.approx(.275)
    assert measure(data, limits)["balanced_accuracy"] == 1
    data[-1]["split"] = "test"
    with pytest.raises(ValueError, match="calibration"):
        fit(data)


def test_roc_tied_scores_and_inverted_order():
    data = rows()
    assert curve(data)["auc"] == 1
    for row in data:
        row["score"] = .25
    assert curve(data)["auc"] == .5
    with pytest.raises(ValueError):
        fit(data)
    for row in data:
        row["score"] = float(row["kind"] != "same")
    assert curve(data)["auc"] == 0
    with pytest.raises(ValueError):
        curve(data[:1])


def test_direction_of_errors_and_margin_gate():
    data = rows()
    data[0]["margin"] = 0.
    m = measure(data, Thresholds(.37, 0))
    assert m["false_accepts"] == m["false_rejects"] == 1
    assert m["far"] == .25 and m["frr"] == .5
    assert m["anomaly_precision"] == .75 and m["anomaly_recall"] == .75
    assert not verdict(data[0], Thresholds(.37, 0))
    assert len([r for r in data if r["hard_negative"]]) == 3
    assert [r["target"] for r in data if r["hard_negative"] and r["kind"]=="outsider"] == ["s1"]


@pytest.mark.parametrize("key", ["speaker", "text_hash", "sha256"])
def test_split_integrity(key):
    data = manifest()
    check_split(data)
    data[-1][key] = data[0][key]
    with pytest.raises(ValueError):
        check_split(data)


def test_production_scorer_and_experiment_agree():
    data = manifest()
    vectors = {row["path"]: np.eye(3)[i] for row, i in zip(data, [0, 0, 1, 1, 2])}
    pairs = trials(data, vectors, "calibration")
    assert len(pairs) == 6
    for r in pairs:
        scores = score_identity(vectors[r["path"]], {"calibrationa": np.eye(3)[0],
                                  "calibrationb": np.eye(3)[1]}, r["target"], Thresholds(.4, .1))
        assert scores["self_similarity"] == r["score"]
        assert scores["margin"] == r["margin"]
        assert verdict(r, Thresholds(.4, .1)) == (scores["status"] == "identity_pass")
    del vectors[data[0]["path"]]
    with pytest.raises(ValueError, match="reference"):
        trials(data, vectors, "calibration")


def test_preview_guard(tmp_path):
    assert main(["b-auto", "job", "--output", str(tmp_path / "report.json"),
                 "--db", str(tmp_path / "demo.db"), "--threshold-file", "test.json", "--submit"]) == 2
    assert main(["evaluate", "example.json", "--self-min", ".2", "--margin-min", ".1",
                 "--threshold-file", "test.json"]) == 2


def test_derived_config_pinned_to_preprocessing():
    root = Path(__file__).resolve().parents[1]
    cfg = json.loads((root / "reports/calibration/thresholds.json").read_bytes())
    assert load_preview(cfg, cfg["model"]).margin_min >= 0
    modified = copy.deepcopy(cfg["model"])
    modified["frontend"] = "incompatible"
    with pytest.raises(ValueError, match="frontend"):
        load_preview(cfg, modified)
