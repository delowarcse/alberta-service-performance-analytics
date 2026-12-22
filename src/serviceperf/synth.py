"""Seeded synthetic event log for a fictional online service.

The data exist to test the release impact methods. The release date and the
size of its effect are set here, so every estimate can be checked against the
truth. Nothing in the data describes a real service, organization or person.

The service is "ePermit renewal", a fictional online form. A new version with
an address lookup was tested in an A/B experiment and then released to
everyone. The release raises the probability that someone who starts the form
completes it by a fixed number of percentage points (the true effect), cuts
form errors and lifts satisfaction a little.

Generation works in two layers that share one daily plan:

1. `day_plan` sets, for every day, the expected number of sessions and the
   completion probability with and without the new version. Seasonality,
   growth and an autocorrelated day-to-day wobble live here.
2. `generate` draws individual sessions, survey answers and feedback from the
   plan; `simulate_daily` draws only daily totals from the same plan, which
   is fast enough to repeat hundreds of times when checking whether a
   method's confidence intervals cover the true effect as often as claimed.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

SERVICE_NAME = "ePermit renewal (fictional)"

DEVICES = ("mobile", "desktop", "tablet")
DEVICE_SHARE = (0.55, 0.38, 0.07)
# Completion is harder on a phone; the release effect is the same on every device.
DEVICE_COMPLETION_OFFSET = {"mobile": -0.05, "desktop": 0.05, "tablet": 0.0}
DEVICE_START_RATE = {"mobile": 0.50, "desktop": 0.60, "tablet": 0.55}
CHANNELS = ("search", "direct", "email reminder", "referral")
CHANNEL_SHARE = (0.45, 0.25, 0.20, 0.10)

# Monday first. Fewer people renew permits at the weekend.
WEEKDAY_FACTOR = (1.15, 1.10, 1.05, 1.00, 0.90, 0.55, 0.50)


@dataclass(frozen=True)
class SynthConfig:
    seed: int = 42
    start: str = "2025-01-01"
    end: str = "2026-06-30"
    sessions_per_day: float = 600.0
    yearly_growth: float = 0.10
    # Renewal deadline at the end of March brings a peak of traffic, and the
    # extra load costs a little completion.
    peak_day_of_year: int = 80
    peak_width_days: float = 25.0
    peak_volume_lift: float = 0.60
    peak_completion_dip: float = 0.02
    baseline_completion: float = 0.62
    completion_trend_per_year: float = 0.01
    # Day-to-day wobble in completion: AR(1), shared by everyone that day.
    daily_noise_sd: float = 0.012
    daily_noise_ar: float = 0.5
    # The A/B experiment runs from experiment_start to the day before release.
    experiment_start: str = "2025-09-02"
    release_date: str = "2025-10-01"
    experiment_share_b: float = 0.5
    # The truth that the impact analysis should recover.
    completion_effect: float = 0.06
    error_rate_old: float = 0.35
    error_effect_relative: float = -0.30
    satisfaction_effect: float = 0.30
    survey_rate: float = 0.12
    feedback_rate: float = 0.45
    monthly_fixed_cost: float = 42_000.0
    cost_per_session: float = 0.35

    def dates(self) -> pd.DatetimeIndex:
        return pd.date_range(self.start, self.end, freq="D")


@dataclass
class SynthData:
    sessions: pd.DataFrame
    survey: pd.DataFrame
    costs: pd.DataFrame
    feedback_truth: pd.DataFrame
    truth: dict = field(default_factory=dict)


# --------------------------------------------------------------------------
# Daily plan
# --------------------------------------------------------------------------


def _peak(doy: np.ndarray, centre: int, width: float) -> np.ndarray:
    # Circular distance so a peak near New Year wraps around correctly.
    d = np.minimum(np.abs(doy - centre), 365 - np.abs(doy - centre))
    return np.exp(-0.5 * (d / width) ** 2)


def day_plan(cfg: SynthConfig, rng: np.random.Generator) -> pd.DataFrame:
    """Expected sessions and completion probabilities for every day."""
    dates = cfg.dates()
    t_years = (dates - dates[0]).days.to_numpy() / 365.25
    doy = dates.dayofyear.to_numpy()
    peak = _peak(doy, cfg.peak_day_of_year, cfg.peak_width_days)
    weekday = np.array(WEEKDAY_FACTOR)[dates.dayofweek.to_numpy()]
    expected = (
        cfg.sessions_per_day
        * weekday
        * (1 + cfg.peak_volume_lift * peak)
        * (1 + cfg.yearly_growth) ** t_years
    )

    noise = np.zeros(len(dates))
    innovation_sd = cfg.daily_noise_sd * np.sqrt(1 - cfg.daily_noise_ar**2)
    for i in range(len(dates)):
        prev = noise[i - 1] if i else rng.normal(0, cfg.daily_noise_sd)
        noise[i] = cfg.daily_noise_ar * prev + rng.normal(0, innovation_sd)

    p_old = (
        cfg.baseline_completion
        + cfg.completion_trend_per_year * t_years
        - cfg.peak_completion_dip * peak
        + noise
    )
    release = pd.Timestamp(cfg.release_date)
    exp_start = pd.Timestamp(cfg.experiment_start)
    phase = np.where(
        dates >= release, "released", np.where(dates >= exp_start, "experiment", "before")
    )
    return pd.DataFrame(
        {
            "date": dates,
            "expected_sessions": expected,
            "p_complete_old": p_old,
            "p_complete_new": p_old + cfg.completion_effect,
            "phase": phase,
        }
    )


# --------------------------------------------------------------------------
# Session-level event log
# --------------------------------------------------------------------------


def generate(cfg: SynthConfig | None = None) -> SynthData:
    cfg = cfg or SynthConfig()
    rng = np.random.default_rng(cfg.seed)
    plan = day_plan(cfg, rng)
    n_per_day = rng.poisson(plan["expected_sessions"].to_numpy())
    n = int(n_per_day.sum())
    day_idx = np.repeat(np.arange(len(plan)), n_per_day)
    date = plan["date"].to_numpy()[day_idx]
    phase = plan["phase"].to_numpy()[day_idx]

    device = rng.choice(DEVICES, size=n, p=DEVICE_SHARE)
    channel = rng.choice(CHANNELS, size=n, p=CHANNEL_SHARE)
    returning = rng.random(n) < 0.3

    arm = np.full(n, None, dtype=object)
    in_exp = phase == "experiment"
    arm[in_exp] = np.where(rng.random(int(in_exp.sum())) < cfg.experiment_share_b, "B", "A")
    new_version = (phase == "released") | (arm == "B")

    start_p = np.vectorize(DEVICE_START_RATE.get)(device)
    started = rng.random(n) < start_p
    offset = np.vectorize(DEVICE_COMPLETION_OFFSET.get)(device)
    p_complete = np.where(
        new_version,
        plan["p_complete_new"].to_numpy()[day_idx],
        plan["p_complete_old"].to_numpy()[day_idx],
    )
    p_complete = np.clip(p_complete + offset, 0.01, 0.99)
    completed = started & (rng.random(n) < p_complete)

    err_rate = cfg.error_rate_old * np.where(new_version, 1 + cfg.error_effect_relative, 1.0)
    err_rate = err_rate * np.where(device == "mobile", 1.3, 1.0)
    errors = np.where(started, rng.poisson(err_rate), 0)
    page_views = 1 + rng.poisson(1.5, n) + np.where(started, 3 + rng.poisson(2.0, n), 0)
    duration = np.round(rng.lognormal(np.where(started, 5.6, 4.2), 0.6)).astype(int)

    sessions = pd.DataFrame(
        {
            "session_id": [f"S{i:07d}" for i in range(1, n + 1)],
            "session_date": pd.to_datetime(date).date,
            "service": SERVICE_NAME,
            "device": device,
            "channel": channel,
            "user_type": np.where(returning, "returning", "new"),
            "version": np.where(new_version, "new", "old"),
            "experiment_arm": arm,
            "form_started": started,
            "form_completed": completed,
            "error_count": errors,
            "page_views": page_views,
            "duration_seconds": duration,
        }
    )

    survey, feedback_truth = _survey(cfg, rng, sessions)
    costs = _costs(cfg, sessions)
    truth = {
        "service": SERVICE_NAME,
        "config": asdict(cfg),
        "true_effects": {
            "completion_rate_points": cfg.completion_effect,
            "error_rate_relative": cfg.error_effect_relative,
            # Direct effect only: higher completion and fewer errors add to it.
            "satisfaction_points_direct": cfg.satisfaction_effect,
        },
        "release_date": cfg.release_date,
        "experiment": {
            "start": cfg.experiment_start,
            "end": str(pd.Timestamp(cfg.release_date) - pd.Timedelta(days=1))[:10],
        },
    }
    return SynthData(sessions, survey, costs, feedback_truth, truth)


# --------------------------------------------------------------------------
# Satisfaction survey and free-text feedback
# --------------------------------------------------------------------------

# Each theme has several phrasings. Like real comments about one problem,
# they mostly share the words for it (address, upload, payment), and a few
# words cross themes (documents, proof of address, clear), so grouping them
# is possible but not trivial. The number of phrasings per theme fixes the
# random draws, so changing the wording changes nothing else in the data.
THEMES: dict[str, list[str]] = {
    "address lookup": [
        "The address lookup could not find my street.",
        "I had to type my address three times before the address lookup accepted it.",
        "Address lookup kept saying my postal code was not valid.",
        "Could not find my rural address in the address search.",
        "The address field cleared itself when I went back a page.",
        "The address lookup would not accept my apartment number.",
        "Address search is very slow and then shows nothing.",
        "My new address is not in the address lookup yet.",
    ],
    "document upload": [
        "The document upload kept failing for my PDF.",
        "Upload would not accept a photo of my document.",
        "The upload size limit is too small for scanned documents.",
        "Uploading my proof of residence document failed twice.",
        "I could not tell if my document upload worked.",
        "The upload button does nothing when I pick a file.",
    ],
    "payment": [
        "The payment page timed out and I am not sure if I was charged.",
        "My credit card payment was declined but the card works everywhere else.",
        "Payment failed at the last step and I had to start over.",
        "No payment confirmation was shown after I paid.",
        "I was charged twice for one renewal payment.",
    ],
    "sign in": [
        "Could not sign in to my account.",
        "The password reset email never arrived so I could not sign in.",
        "It signed me out of my account in the middle of the form.",
        "Too many steps to verify my account before I could sign in.",
        "The sign in page kept looping back to the start.",
    ],
    "mobile layout": [
        "The buttons are too small on my phone.",
        "The form does not fit on my phone screen.",
        "Hard to read the text on my phone.",
        "On mobile the next button is hidden under the keyboard.",
        "Scrolling on my phone keeps jumping back to the top of the screen.",
    ],
    "unclear instructions": [
        "The instructions did not say which documents I needed.",
        "The instructions about eligibility were confusing.",
        "The instructions were not clear about what counts as proof of address.",
        "The form uses terms the instructions never explain.",
        "The instructions do not say how long the renewal takes.",
    ],
    "fast and easy": [
        "Quick and easy, done in five minutes.",
        "Much faster and easier than going in person.",
        "Simple and easy process, thank you.",
        "Easy to follow and the confirmation came right away.",
        "Very quick and easy renewal this year.",
        "Clear and quick, no problems at all.",
    ],
}
_OPENERS = ("", "", "", "Honestly, ", "Overall ", "Just so you know, ")
_CLOSERS_NEGATIVE = ("", "", "", " Please fix this.", " Otherwise fine.", " It was frustrating.")
_CLOSERS_POSITIVE = ("", "", "", " Thanks.", " Great job.", " Will use it again.")


def _theme_weights(completed: bool, new_version: bool, mobile: bool) -> np.ndarray:
    w = {
        "address lookup": 0.26,
        "document upload": 0.16,
        "payment": 0.12,
        "sign in": 0.12,
        "mobile layout": 0.08,
        "unclear instructions": 0.14,
        "fast and easy": 0.12,
    }
    if new_version:  # the release fixed most address problems
        w["address lookup"] = 0.07
    if mobile:
        w["mobile layout"] *= 2.5
    if completed:
        w["fast and easy"] = 1.20
    v = np.array([w[t] for t in THEMES])
    return v / v.sum()


def _survey(cfg: SynthConfig, rng: np.random.Generator, s: pd.DataFrame):
    asked = s["form_started"].to_numpy() & (rng.random(len(s)) < cfg.survey_rate * 2)
    respond = asked & (rng.random(len(s)) < 0.5)
    r = s.loc[respond].reset_index(drop=True)
    new = (r["version"] == "new").to_numpy()
    mean = (
        3.2
        + 0.9 * r["form_completed"].to_numpy()
        - 0.25 * np.minimum(r["error_count"].to_numpy(), 3)
        + cfg.satisfaction_effect * new
    )
    score = np.clip(np.rint(rng.normal(mean, 0.9)), 1, 5).astype(int)

    has_text = rng.random(len(r)) < cfg.feedback_rate
    themes = list(THEMES)
    texts: list[str | None] = []
    truth_rows = []
    for i in range(len(r)):
        if not has_text[i]:
            texts.append(None)
            continue
        w = _theme_weights(
            bool(r.at[i, "form_completed"]), bool(new[i]), r.at[i, "device"] == "mobile"
        )
        theme = themes[rng.choice(len(themes), p=w)]
        phrase = THEMES[theme][rng.integers(len(THEMES[theme]))]
        opener = _OPENERS[rng.integers(len(_OPENERS))]
        if opener and not phrase.startswith("I "):
            phrase = phrase[0].lower() + phrase[1:]
        closers = _CLOSERS_POSITIVE if theme == "fast and easy" else _CLOSERS_NEGATIVE
        texts.append(f"{opener}{phrase}{closers[rng.integers(len(closers))]}")
        truth_rows.append({"session_id": r.at[i, "session_id"], "theme": theme})

    survey = pd.DataFrame(
        {
            "session_id": r["session_id"],
            "response_date": r["session_date"],
            "service": r["service"],
            "version": r["version"],
            "satisfaction": score,
            "feedback_text": texts,
        }
    )
    return survey, pd.DataFrame(truth_rows, columns=["session_id", "theme"])


def _costs(cfg: SynthConfig, s: pd.DataFrame) -> pd.DataFrame:
    month = pd.to_datetime(s["session_date"]).dt.to_period("M")
    per_month = s.groupby(month).size()
    return pd.DataFrame(
        {
            "month": per_month.index.to_timestamp().date,
            "service": SERVICE_NAME,
            "operating_cost": np.round(
                cfg.monthly_fixed_cost + cfg.cost_per_session * per_month.to_numpy(), 2
            ),
        }
    )


# --------------------------------------------------------------------------
# Fast daily simulation for coverage checks
# --------------------------------------------------------------------------


def simulate_daily(cfg: SynthConfig, seed: int) -> pd.DataFrame:
    """Daily form starts and completions by arm, drawn from the same plan.

    Device mix is folded into the average start and completion rates, which
    leaves the true release effect unchanged because it is the same on every
    device.
    """
    rng = np.random.default_rng(seed)
    plan = day_plan(cfg, rng)
    sessions = rng.poisson(plan["expected_sessions"].to_numpy())
    start_rate = float(np.dot(DEVICE_SHARE, [DEVICE_START_RATE[d] for d in DEVICES]))
    # Weight device offsets by who starts the form, not by who visits.
    starters = np.array(DEVICE_SHARE) * np.array([DEVICE_START_RATE[d] for d in DEVICES])
    offset = float(
        np.dot(starters / starters.sum(), [DEVICE_COMPLETION_OFFSET[d] for d in DEVICES])
    )
    starts = rng.binomial(sessions, start_rate)
    phase = plan["phase"].to_numpy()
    share_b = np.where(
        phase == "experiment", cfg.experiment_share_b, np.where(phase == "released", 1.0, 0.0)
    )
    starts_b = rng.binomial(starts, share_b)
    starts_a = starts - starts_b
    p_a = np.clip(plan["p_complete_old"].to_numpy() + offset, 0.01, 0.99)
    p_b = np.clip(plan["p_complete_new"].to_numpy() + offset, 0.01, 0.99)
    return pd.DataFrame(
        {
            "date": plan["date"],
            "phase": phase,
            "starts_a": starts_a,
            "completions_a": rng.binomial(starts_a, p_a),
            "starts_b": starts_b,
            "completions_b": rng.binomial(starts_b, p_b),
        }
    )


# --------------------------------------------------------------------------
# Writing
# --------------------------------------------------------------------------


def write(out_dir: Path, cfg: SynthConfig | None = None) -> dict[str, Path]:
    data = generate(cfg)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "sessions": out_dir / "sessions.csv",
        "survey": out_dir / "survey.csv",
        "costs": out_dir / "costs.csv",
        "feedback_truth": out_dir / "feedback_truth.csv",
        "truth": out_dir / "truth.json",
    }
    data.sessions.to_csv(paths["sessions"], index=False)
    data.survey.to_csv(paths["survey"], index=False)
    data.costs.to_csv(paths["costs"], index=False)
    data.feedback_truth.to_csv(paths["feedback_truth"], index=False)
    paths["truth"].write_text(json.dumps(data.truth, indent=2), encoding="utf-8")
    return paths
