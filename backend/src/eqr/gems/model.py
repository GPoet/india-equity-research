"""The gem model: odds that a stock gains enough in a quarter to clear 20% after tax and
costs, and odds that it crashes. Fitted on earlier years, judged on later ones it never saw."""

from __future__ import annotations

import json
import pickle
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

from eqr.gems.features import FEATURES

TAX = 0.208  # short-term capital gains on listed shares: 20% + 4% cess (no surcharge assumed)
COSTS = 0.015  # round trip: STT and charges (~0.25%) plus price impact on smaller stocks
TARGET_AFTER_TAX = 0.20
GAIN_BAR = round(TARGET_AFTER_TAX / (1 - TAX) + COSTS, 4)  # gross quarterly gain needed (~0.2675)
CRASH_BAR = -0.20
TOP_N = 20
LIQUID = 1e7  # Rs 1 crore a day


def after_tax(gross: np.ndarray) -> np.ndarray:
    """Quarterly return after costs and tax (losses are not taxed; set-off ignored)."""
    net = gross - COSTS
    return np.where(net > 0, net * (1 - TAX), net)


@dataclass
class GemModel:
    gain: HistGradientBoostingClassifier
    crash: HistGradientBoostingClassifier
    meta: dict[str, Any]

    def score(self, X: pd.DataFrame) -> pd.DataFrame:
        x = X[list(self.features)].to_numpy(dtype="float64")
        return pd.DataFrame(
            {
                "p_gain": self.gain.predict_proba(x)[:, 1],
                "p_crash": self.crash.predict_proba(x)[:, 1],
            },
            index=X.index,
        )

    @property
    def features(self) -> tuple[str, ...]:
        return tuple(self.meta.get("features", FEATURES))

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(pickle.dumps(self))
        path.with_suffix(".json").write_text(json.dumps(self.meta, indent=2, default=str))

    @staticmethod
    def load(path: Path) -> GemModel | None:
        return pickle.loads(path.read_bytes()) if path.exists() else None


def _clf() -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        max_iter=300,
        learning_rate=0.05,
        max_leaf_nodes=31,
        min_samples_leaf=200,
        l2_regularization=1.0,
        early_stopping=True,
        validation_fraction=0.15,
        random_state=7,
    )


def fit(train: pd.DataFrame, features: tuple[str, ...] = FEATURES) -> GemModel:
    known = train[train["fwd_return"].notna()]
    x = known[list(features)].to_numpy(dtype="float64")
    gain = _clf().fit(x, (known["fwd_return"] >= GAIN_BAR).astype(int))
    crash = _clf().fit(x, (known["fwd_return"] <= CRASH_BAR).astype(int))
    return GemModel(
        gain,
        crash,
        {
            "gain_bar": GAIN_BAR,
            "crash_bar": CRASH_BAR,
            "features": list(features),
            "train_rows": len(known),
            "train_from": str(known["day"].min()),
            "train_to": str(known["day"].max()),
        },
    )


def rank_score(scored: pd.DataFrame) -> pd.Series:
    """Rank candidates by their odds of clearing the bar. Chosen on 2024 (a validation year the
    final test never sees) over crash-penalised variants: higher average after tax, at the cost
    of somewhat more crashes. Crash odds are still shown beside every pick."""
    return scored["p_gain"]


def evaluate(model: GemModel, test: pd.DataFrame, top_n: int = TOP_N) -> dict[str, Any]:
    """Each test month: the model's top picks against every eligible stock (picking at random)."""
    known = test[test["fwd_return"].notna()].copy()
    known[["p_gain", "p_crash"]] = model.score(known)
    known["rank"] = rank_score(known)
    picks = known.sort_values("rank", ascending=False).groupby("day").head(top_n)

    def stats(df: pd.DataFrame) -> dict[str, float]:
        r = df["fwd_return"].to_numpy()
        return {
            "n": int(len(r)),
            "hit_rate": float((r >= GAIN_BAR).mean()),
            "crash_rate": float((r <= CRASH_BAR).mean()),
            "mean_after_tax": float(after_tax(r).mean()),
            "median_after_tax": float(np.median(after_tax(r))),
        }

    by_month = picks.groupby("day").apply(
        lambda d: float(after_tax(d["fwd_return"].to_numpy()).mean()), include_groups=False
    )
    liquid = known[known["avg_turnover"] >= LIQUID]
    liquid_picks = liquid.sort_values("rank", ascending=False).groupby("day").head(top_n)
    return {
        "months": int(known["day"].nunique()),
        "picks": stats(picks),
        "everything": stats(known),
        # the same test on stocks trading Rs 1 crore+ a day, where larger positions are possible
        "liquid_picks": stats(liquid_picks),
        "liquid_everything": stats(liquid),
        "pick_month_after_tax": {str(k): v for k, v in by_month.items()},
        "months_picks_hit_20pct_after_tax": int((by_month >= TARGET_AFTER_TAX).sum()),
    }
