"""Resource estimation from measured jobs (no Django; numpy only).

The platform does not estimate resources from theory. Every finished job records what it
actually used (``usage_probe`` → ``resource_usage`` collection, see
backend/apps/calculations/resource_usage.py). For a new request each stage's
core-hours and peak memory are predicted from those records:

    log(y) = b0 + b1·log(atoms) + b2·log(k-points) + b3·log(cutoff) + b4·spin + b5·log(calculations)

``y`` is core-hours per job (wall time × allocated cores) or peak memory per job (MB).
One model is fitted per (program, stage). The method, if it has enough records, gets a
model of its own. The fit is ridge-regularised towards typical scaling exponents
(``PRIOR``). With one or two records it is therefore those exponents anchored at the
measurements. With many records the data decide. The spread of the residuals gives an
upper estimate that the Slurm time limit uses.

Features come only from the request: the cell (atoms, reciprocal lattice, volume), the
program's k-point and cutoff parameters (one rule per parameter name), spin polarization
and the number of calculations a stage runs (EOS points, displacements). See
:func:`stage_features`.

Until a stage has a measurement, the program catalog's default numbers are used (``basis
= "default"``) and the estimate says so. The adapters call :func:`predict`, and the web
backend installs the database-backed predictor with :func:`set_predictor` at start-up.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

FEATURES = ("log_sites", "log_kpoints", "log_cutoff", "spin", "log_calcs")
# Typical exponents of plane-wave / Gaussian DFT, used only to regularise sparse data.
PRIOR = {
    "core_hours": {
        "log_sites": 2.0,
        "log_kpoints": 1.0,
        "log_cutoff": 1.5,
        "spin": math.log(1.8),
        "log_calcs": 1.0,
    },
    "memory_mb": {
        "log_sites": 1.2,
        "log_kpoints": 0.3,
        "log_cutoff": 1.5,
        "spin": math.log(1.4),
        "log_calcs": 0.0,
    },
}
RIDGE = 2.0  # strength of the pull towards PRIOR (in log units, per coefficient)
HIGH_QUANTILE_SIGMA = 1.0  # upper estimate = prediction × exp(1 σ of the residuals)
MIN_SIGMA = 0.25  # never claim more precision than ±28 %
MIN_SAMPLES_METHOD = 3  # records before a method gets its own model

_BASIS_SIZE = {"light": 1.0, "intermediate": 1.5, "tight": 2.0, "really_tight": 3.0}
_SPIN_KEYS = (
    ("spin_polarized", (True, "true", "yes")),
    ("ispin", (2, "2")),
    ("spin_mode", ("polarized",)),
    ("spin", ("collinear", "polarized", True)),
    ("lsda", (True,)),
)


@dataclass
class Prediction:
    core_hours: float  # per job, median
    core_hours_high: float  # per job, upper estimate (walltime)
    memory_mb: float | None  # per job, median peak
    memory_mb_high: float | None
    samples: int
    basis: str  # "measured" (program+stage) or "measured:method"


Predictor = Callable[[str, str, str | None, dict], "Prediction | None"]
_predictor: Predictor | None = None


def set_predictor(fn: Predictor | None) -> None:
    """Install the database-backed predictor (backend start-up); None removes it
    (tests)."""
    global _predictor
    _predictor = fn


def predict(
    program_id: str, stage: str, method_id: str | None, features: dict
) -> Prediction | None:
    if _predictor is None:
        return None
    try:
        return _predictor(program_id, stage, method_id, features)
    except Exception:  # noqa: BLE001 - estimation must never break validation
        return None


# --- features -------------------------------------------------------------------------


def _kpoints(params: dict, facts, stage_keys: tuple[str, ...], dos_stage: bool) -> int:
    from backend.engines.workflow.adapters.staged import (
        kpoint_count,
        kpoints_from_density,
        kpoints_from_reciprocal_density,
    )

    def pick(*names):
        for name in names:
            dos_name = f"dos_{name}"
            if (
                dos_stage
                and params.get(dos_name)
                and (not stage_keys or dos_name in stage_keys)
            ):
                return name, float(params[dos_name])
            if params.get(name):
                return name, float(params[name])
        return None, None

    name, value = pick("kspacing", "kppa", "kpoint_density", "k_density")
    if name == "kspacing":
        return kpoint_count(facts.reciprocal_abc, value)
    if name == "kppa":
        return max(1, round(value / max(1, facts.n_sites)))
    if name == "kpoint_density":
        return kpoints_from_reciprocal_density(facts.volume, value)
    if name == "k_density":
        return kpoints_from_density(facts.reciprocal_abc, value)
    return 1


def _cutoff(params: dict) -> float:
    for name in ("ecutwfc", "encut", "ecut", "cutoff"):
        if params.get(name):
            return float(params[name])
    basis = params.get("basis")
    return _BASIS_SIZE.get(str(basis), 1.0) if basis else 1.0


def _spin(params: dict) -> bool:
    return any(params.get(key) in values for key, values in _SPIN_KEYS)


DOS_STAGES = frozenset(
    {"nscf_uniform", "pdos", "dos", "optics", "transport", "nscf_optics"}
)


def stage_features(adapter: Any, key: str, request) -> dict:
    """Measurable description of one stage of a request (stored with the job's usage
    record)."""
    params, facts = request.parameters, request.structure
    stage_keys = tuple(getattr(adapter, "stage_parameter_keys", {}).get(key, ()))
    calcs = 1.0
    per_stage = getattr(adapter, "calculations_per_stage", None)
    if callable(per_stage):
        try:
            calcs = float(per_stage(key, request)) or 1.0
        except Exception:  # noqa: BLE001 - adapters without a count for this stage
            calcs = 1.0
    return {
        "sites": int(facts.n_sites),
        "elements": len(set(facts.elements)),
        "kpoints": int(_kpoints(params, facts, stage_keys, key in DOS_STAGES)),
        "cutoff": float(_cutoff(params)),
        "spin": bool(_spin(params)),
        "calcs": float(max(calcs, 0.01)),
    }


def feature_vector(features: dict) -> list[float]:
    return [
        math.log(max(1, features.get("sites") or 1)),
        math.log(max(1, features.get("kpoints") or 1)),
        math.log(max(1e-3, float(features.get("cutoff") or 1.0))),
        1.0 if features.get("spin") else 0.0,
        math.log(max(0.01, float(features.get("calcs") or 1.0))),
    ]


# --- fitting --------------------------------------------------------------------------


@dataclass
class LogLinearModel:
    intercept: float
    coef: list[float]
    sigma: float
    samples: int

    def predict(self, features: dict) -> tuple[float, float]:
        y = self.intercept + float(np.dot(self.coef, feature_vector(features)))
        return math.exp(y), math.exp(y + HIGH_QUANTILE_SIGMA * self.sigma)

    def to_dict(self) -> dict:
        return {
            "intercept": round(self.intercept, 4),
            "coef": dict(zip(FEATURES, (round(c, 3) for c in self.coef))),
            "sigma": round(self.sigma, 3),
            "samples": self.samples,
        }


def fit(rows: list[tuple[dict, float]], target: str) -> LogLinearModel | None:
    """Ridge fit of log(value) on the features, pulled towards PRIOR[target]; None
    without data."""
    rows = [(f, v) for f, v in rows if v and v > 0]
    if not rows:
        return None
    X = np.array([feature_vector(f) for f, _ in rows])
    y = np.log(np.array([v for _, v in rows]))
    b0 = np.array([PRIOR[target][name] for name in FEATURES])
    # Centre so that the (unpenalised) intercept absorbs the mean; then ridge towards
    # b0.
    xm, ym = X.mean(axis=0), y.mean()
    Xc, yc = X - xm, y - ym
    A = Xc.T @ Xc + RIDGE * np.eye(len(FEATURES))
    coef = np.linalg.solve(A, Xc.T @ yc + RIDGE * b0)
    intercept = float(ym - xm @ coef)
    residuals = y - (intercept + X @ coef)
    dof = max(1, len(rows) - 1)
    sigma = (
        max(MIN_SIGMA, float(np.sqrt((residuals**2).sum() / dof)))
        if len(rows) > 1
        else 0.5
    )
    return LogLinearModel(
        intercept=intercept, coef=coef.tolist(), sigma=sigma, samples=len(rows)
    )


def model_error(rows: list[tuple[dict, float]], target: str) -> float | None:
    """Leave-one-out median absolute relative error of :func:`fit` (for the admin
    page)."""
    if len(rows) < 3:
        return None
    errors = []
    for i, (features, value) in enumerate(rows):
        model = fit(rows[:i] + rows[i + 1 :], target)
        if model and value > 0:
            errors.append(abs(model.predict(features)[0] - value) / value)
    return float(np.median(errors)) if errors else None
