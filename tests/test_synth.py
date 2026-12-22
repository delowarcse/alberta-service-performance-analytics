import json

import numpy as np
import pandas as pd
import pytest

from serviceperf import synth


@pytest.fixture(scope="module")
def data():
    return synth.generate(synth.SynthConfig(start="2025-06-01", end="2025-12-31"))


def test_generation_is_reproducible():
    cfg = synth.SynthConfig(start="2025-09-01", end="2025-10-31", sessions_per_day=100)
    a, b = synth.generate(cfg), synth.generate(cfg)
    pd.testing.assert_frame_equal(a.sessions, b.sessions)
    pd.testing.assert_frame_equal(a.survey, b.survey)
    c = synth.generate(
        synth.SynthConfig(start="2025-09-01", end="2025-10-31", sessions_per_day=100, seed=7)
    )
    assert not a.sessions["form_completed"].equals(c.sessions["form_completed"])


def test_phases_and_arms(data):
    s = data.sessions
    dates = pd.to_datetime(s["session_date"])
    before = dates < "2025-09-02"
    exp = (dates >= "2025-09-02") & (dates < "2025-10-01")
    after = dates >= "2025-10-01"
    assert (
        s.loc[before, "experiment_arm"].isna().all() and (s.loc[before, "version"] == "old").all()
    )
    assert set(s.loc[exp, "experiment_arm"]) == {"A", "B"}
    assert (s.loc[exp & (s["experiment_arm"] == "B"), "version"] == "new").all()
    assert (s.loc[after, "version"] == "new").all()
    # Only someone who starts the form can complete it or hit a form error.
    assert not (s["form_completed"] & ~s["form_started"]).any()
    assert (s.loc[~s["form_started"], "error_count"] == 0).all()


def test_ab_difference_is_close_to_the_true_effect(data):
    s = data.sessions
    st = s[s["form_started"] & s["experiment_arm"].notna()]
    rate = st.groupby("experiment_arm")["form_completed"].mean()
    # About 4,000 starts per arm: the standard error of the difference is about 0.01.
    assert abs((rate["B"] - rate["A"]) - 0.06) < 0.035


def test_release_cuts_address_complaints(data):
    fb = data.survey.merge(data.feedback_truth, on="session_id")
    share = fb.groupby("version")["theme"].apply(lambda t: (t == "address lookup").mean())
    assert share["old"] > 2 * share["new"]


def test_feedback_text_reads_naturally(data):
    texts = data.survey["feedback_text"].dropna()
    assert len(texts) == len(data.feedback_truth)
    assert not texts.str.contains(r", i ").any()
    positive = data.survey.merge(data.feedback_truth, on="session_id")
    positive = positive[positive["theme"] == "fast and easy"]["feedback_text"]
    assert not positive.str.contains("Please fix this|frustrating").any()
    assert all(t.isascii() for t in texts)


def test_satisfaction_scale_and_costs(data):
    assert data.survey["satisfaction"].between(1, 5).all()
    assert (data.costs["operating_cost"] > 0).all()
    assert len(data.costs) == 7  # June to December


def test_truth_records_the_effects(data):
    t = data.truth
    assert t["true_effects"]["completion_rate_points"] == 0.06
    assert t["experiment"] == {"start": "2025-09-02", "end": "2025-09-30"}
    json.dumps(t)  # serializable


def test_simulate_daily_matches_the_plan():
    cfg = synth.SynthConfig()
    d = synth.simulate_daily(cfg, seed=3)
    assert len(d) == len(cfg.dates())
    assert (d.loc[d["phase"] == "before", "starts_b"] == 0).all()
    assert (d.loc[d["phase"] == "released", "starts_a"] == 0).all()
    exp = d[d["phase"] == "experiment"]
    assert exp["starts_a"].sum() > 0 and exp["starts_b"].sum() > 0
    pre = d[d["phase"] == "before"]
    post = d[d["phase"] == "released"]
    p_pre = pre["completions_a"].sum() / pre["starts_a"].sum()
    p_post = post["completions_b"].sum() / post["starts_b"].sum()
    assert 0.03 < p_post - p_pre < 0.10


def test_peak_wraps_around_new_year():
    doy = np.array([1, 365, 183])
    v = synth._peak(doy, centre=2, width=10)
    assert v[0] > 0.99 and v[1] > 0.9 and v[2] < 1e-6


def test_write(tmp_path):
    paths = synth.write(tmp_path, synth.SynthConfig(start="2025-09-01", end="2025-09-10"))
    assert all(p.exists() for p in paths.values())
    assert pd.read_csv(paths["sessions"]).shape[0] > 0
