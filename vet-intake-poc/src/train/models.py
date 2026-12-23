"""Candidate models (reference spec 18), Platt calibration (18.3) and thresholds (19). Artifacts are portable: JSON or LightGBM text, never pickle."""
from __future__ import annotations

import numpy as np
import lightgbm as lgb
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss

from .common import SEED_MODEL, canon

C_GRID = [0.01, 0.03, 0.1, 0.3, 1.0, 3.0]
NL_GRID, MCS_GRID = [7, 15], [50, 100]


def _sig(x):
    return 1 / (1 + np.exp(-x))


def _logit(p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


# ------------------------------------------------------------------ logistic regression
def _lr(C):
    return LogisticRegression(penalty="l2", C=C, solver="lbfgs", max_iter=10000, tol=1e-6, fit_intercept=True)


def fit_lr(X, y, fold, cols) -> tuple[dict, dict]:
    """C by 4-fold CV over the TRAIN hash folds (mean log loss, ties -> smaller C), then refit on all TRAIN."""
    scores = {}
    for C in C_GRID:
        ls = []
        for k in range(4):
            tr, te = fold != k, fold == k
            ls.append(log_loss(y[te], _lr(C).fit(X[tr], y[tr]).predict_proba(X[te])[:, 1], labels=[0, 1]))
        scores[C] = float(np.mean(ls))
    best = min(C_GRID, key=lambda C: (round(scores[C], 12), C))
    m = _lr(best).fit(X, y)
    art = {"algorithm": "LR", "C": best, "columns": cols, "coef": [float(v) for v in m.coef_[0]], "intercept": float(m.intercept_[0])}
    return art, {"C": best, "cv_logloss_by_C": {str(k): v for k, v in scores.items()}}


def predict_lr(art: dict, X) -> np.ndarray:
    return _sig(X @ np.asarray(art["coef"]) + art["intercept"])


# ------------------------------------------------------------------ gradient boosted trees
def _gbm(NL, MCS, n, mono):
    return lgb.LGBMClassifier(objective="binary", n_estimators=n, learning_rate=0.03, num_leaves=NL, min_child_samples=MCS,
                              colsample_bytree=0.8, subsample=1.0, reg_lambda=1.0, random_state=SEED_MODEL, deterministic=True,
                              force_row_wise=True, n_jobs=1, verbose=-1, monotone_constraints=mono)


def fit_gbm(X, y, fold, cols, mono) -> tuple[dict, dict]:
    """(NL, MCS) by 4-fold CV with early stopping on the held-out fold (patience 100); trees = floor(median best iteration); refit on all TRAIN."""
    res = {}
    for NL in NL_GRID:
        for MCS in MCS_GRID:
            ls, its = [], []
            for k in range(4):
                tr, te = fold != k, fold == k
                m = _gbm(NL, MCS, 2000, mono).fit(X[tr], y[tr], eval_set=[(X[te], y[te])], eval_metric="binary_logloss",
                                                  callbacks=[lgb.early_stopping(100, verbose=False)])
                its.append(int(m.best_iteration_))
                ls.append(log_loss(y[te], m.predict_proba(X[te], num_iteration=m.best_iteration_)[:, 1], labels=[0, 1]))
            res[(NL, MCS)] = (float(np.mean(ls)), int(np.floor(np.median(its))))
    NL, MCS = min(res, key=lambda k: (round(res[k][0], 12), k))
    n_trees = max(res[(NL, MCS)][1], 1)
    m = _gbm(NL, MCS, n_trees, mono).fit(X, y)
    art = {"algorithm": "GBM", "num_leaves": NL, "min_child_samples": MCS, "n_trees": n_trees, "columns": cols,
           "model_string": m.booster_.model_to_string()}
    return art, {"num_leaves": NL, "min_child_samples": MCS, "n_trees": n_trees,
                 "cv_logloss": {f"{a}x{b}": v[0] for (a, b), v in res.items()}}


def predict_gbm(art: dict, X) -> np.ndarray:
    return lgb.Booster(model_str=art["model_string"]).predict(X)


def predict(art: dict, X) -> np.ndarray:
    return predict_lr(art, X) if art["algorithm"] == "LR" else predict_gbm(art, X)


# ------------------------------------------------------------------ calibration and thresholds
def platt_fit(p_raw, y) -> dict:
    m = LogisticRegression(penalty=None, solver="lbfgs", max_iter=10000, tol=1e-8).fit(_logit(p_raw)[:, None], y)
    return {"a": float(m.intercept_[0]), "b": float(m.coef_[0][0])}


def platt_apply(cal: dict, p_raw) -> np.ndarray:
    return _sig(cal["a"] + cal["b"] * _logit(p_raw))


def thresholds(q2, q3, label) -> dict:
    """Reference spec 19 on VALIDATION, calibrated outputs, exhaustive search over the fixed grids."""
    q2, q3 = np.round(q2, 6), np.round(np.minimum(q3, q2), 6)
    l3 = label == "L3"
    ge2 = np.isin(label, ["L2", "L3"])
    n3 = int(l3.sum())
    rec = lambda t: float((q3[l3] >= t).sum()) / n3 if n3 else 0.0
    g3 = [round(0.005 * k, 3) for k in range(1, 101)]
    ok3 = [t for t in g3 if rec(t) >= 0.98]
    if not ok3:
        return {"t3": None, "t3_low": None, "t1": None, "failed": "no t3 reaches L3 recall 0.98 on validation"}
    t3 = max(ok3)
    gl = [round(0.001 * k, 3) for k in range(1, int(round(t3 / 0.001)) + 1)]
    okl = [t for t in gl if rec(t) >= 0.995]
    t3_low = max(okl) if okl else 0.001
    t1 = 1.01
    low = q3 < t3_low
    for k in range(50, 100):
        t = round(0.01 * k, 2)
        grp = low & ((1 - q2) >= t)
        a = (grp & l3).sum() / n3 if n3 else 0.0
        b = (grp & ge2).sum() / grp.sum() if grp.sum() else 0.0
        if a <= 0.005 and b <= 0.10:
            t1 = t
            break
    return {"t3": round(t3, 3), "t3_low": round(t3_low, 3), "t1": round(t1, 2), "failed": None}


def artifact_files(name: str, art2: dict, art3: dict, cal: dict, th: dict, meta: dict) -> dict[str, bytes]:
    """Byte content of every artifact of one candidate. Models in portable form; one canonical JSON encoding for everything."""
    files = {}
    for tag, a in (("q2", art2), ("q3", art3)):
        if a["algorithm"] == "LR":
            files[f"{tag}.json"] = canon(a).encode()
        else:
            files[f"{tag}.txt"] = a["model_string"].encode()
            files[f"{tag}_meta.json"] = canon({k: v for k, v in a.items() if k != "model_string"}).encode()
    files["calibration.json"] = canon(cal).encode()
    files["thresholds.json"] = canon(th).encode()
    files["meta.json"] = canon(meta).encode()
    return files
