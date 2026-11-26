"""Reproducible baseline PD model for the synthetic loan portfolio.

The model deliberately uses origination-time features and excludes fields that
would leak current delinquency or loss outcomes. It is a portfolio-project
baseline, not a production or regulatory credit model.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score, roc_curve
from sklearn.model_selection import StratifiedKFold, TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

RANDOM_STATE = 42
NUMERIC_FEATURES = [
    "BorrowerAge",
    "AnnualIncome_INR",
    "CIBIL_Score_Origination",
    "DTI_Ratio",
    "LTV_AtOrigination",
    "OriginalLoanAmount",
    "OriginalTerm",
    "InterestRate",
    "MonthlyEMI",
]
CATEGORICAL_FEATURES = [
    "EmploymentType",
    "LoanPurpose",
    "OriginationChannel",
    "VehicleType",
    "Region",
]
FEATURES = NUMERIC_FEATURES + CATEGORICAL_FEATURES


def build_model() -> Pipeline:
    numeric = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
        ]
    )
    categorical = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="most_frequent")),
            ("onehot", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
        ]
    )
    preprocess = ColumnTransformer(
        transformers=[
            ("numeric", numeric, NUMERIC_FEATURES),
            ("categorical", categorical, CATEGORICAL_FEATURES),
        ],
        remainder="drop",
    )
    return Pipeline(
        steps=[
            ("preprocess", preprocess),
            (
                "model",
                LogisticRegression(
                    class_weight=None,
                    max_iter=2000,
                    C=0.5,
                    random_state=RANDOM_STATE,
                ),
            ),
        ]
    )


def ks_statistic(y_true: np.ndarray, probability: np.ndarray) -> float:
    fpr, tpr, _ = roc_curve(y_true, probability)
    return float(np.max(tpr - fpr))


def temporal_oof_predictions(
    df: pd.DataFrame,
    X: pd.DataFrame,
    y: np.ndarray,
    *,
    n_splits: int = 3,
) -> tuple[np.ndarray, list[dict[str, object]], np.ndarray]:
    """Create expanding-window out-of-time predictions ordered by origination date."""

    dates = pd.to_datetime(df["OriginationDate"], errors="coerce")
    if dates.isna().any():
        raise ValueError("OriginationDate must be present for temporal validation.")

    order = np.argsort(dates.to_numpy(), kind="mergesort")
    X_time = X.iloc[order].reset_index(drop=True)
    y_time = y[order]
    splitter = TimeSeriesSplit(n_splits=n_splits)
    temporal_probability = np.full(len(df), np.nan, dtype=float)
    fold_metrics: list[dict[str, object]] = []

    for fold, (train_idx, test_idx) in enumerate(splitter.split(X_time), start=1):
        if np.unique(y_time[train_idx]).size != 2:
            raise ValueError("Each temporal training fold must contain both target classes.")
        model = build_model()
        model.fit(X_time.iloc[train_idx], y_time[train_idx])
        probability = model.predict_proba(X_time.iloc[test_idx])[:, 1]
        original_test_idx = order[test_idx]
        temporal_probability[original_test_idx] = probability
        fold_metrics.append(
            {
                "fold": fold,
                "auc": round(float(roc_auc_score(y_time[test_idx], probability)), 4),
                "ks": round(ks_statistic(y_time[test_idx], probability), 4),
                "defaults_in_test": int(y_time[test_idx].sum()),
                "train_end": str(dates.iloc[order[train_idx[-1]]].date()),
                "test_start": str(dates.iloc[order[test_idx[0]]].date()),
                "test_end": str(dates.iloc[order[test_idx[-1]]].date()),
            }
        )

    scored_mask = np.isfinite(temporal_probability)
    return temporal_probability, fold_metrics, scored_mask


def run(data_path: Path, output_dir: Path) -> dict:
    df = pd.read_csv(data_path)
    y = pd.to_numeric(df["IsDefaulted"], errors="coerce").fillna(0).astype(int).to_numpy()
    X = df[FEATURES].copy()
    if np.unique(y).size != 2:
        raise ValueError("IsDefaulted must contain both non-default and default observations.")

    cv = StratifiedKFold(n_splits=3, shuffle=True, random_state=RANDOM_STATE)
    oof_probability = np.zeros(len(df), dtype=float)
    fold_metrics = []
    for fold, (train_idx, test_idx) in enumerate(cv.split(X, y), start=1):
        model = build_model()
        model.fit(X.iloc[train_idx], y[train_idx])
        probability = model.predict_proba(X.iloc[test_idx])[:, 1]
        oof_probability[test_idx] = probability
        fold_metrics.append(
            {
                "fold": fold,
                "auc": round(float(roc_auc_score(y[test_idx], probability)), 4),
                "ks": round(ks_statistic(y[test_idx], probability), 4),
                "defaults_in_test": int(y[test_idx].sum()),
            }
        )

    temporal_probability, temporal_folds, temporal_mask = temporal_oof_predictions(df, X, y)
    temporal_y = y[temporal_mask]
    temporal_p = temporal_probability[temporal_mask]

    metrics = {
        "model": "LogisticRegression",
        "target": "IsDefaulted",
        "rows": int(len(df)),
        "defaults": int(y.sum()),
        "default_rate": round(float(y.mean()), 4),
        "features": FEATURES,
        "evaluation": "3-fold stratified out-of-fold predictions plus 3-fold expanding-window temporal validation",
        "random_state": RANDOM_STATE,
        "oof_auc": round(float(roc_auc_score(y, oof_probability)), 4),
        "oof_ks": round(ks_statistic(y, oof_probability), 4),
        "mean_predicted_pd": round(float(oof_probability.mean()), 4),
        "observed_default_rate": round(float(y.mean()), 4),
        "brier_score": round(float(brier_score_loss(y, oof_probability)), 4),
        "calibration_abs_error": round(float(abs(oof_probability.mean() - y.mean())), 4),
        "folds": fold_metrics,
        "temporal_validation": "3-fold expanding-window TimeSeriesSplit ordered by OriginationDate",
        "temporal_scored_rows": int(temporal_mask.sum()),
        "temporal_auc": round(float(roc_auc_score(temporal_y, temporal_p)), 4),
        "temporal_ks": round(ks_statistic(temporal_y, temporal_p), 4),
        "temporal_brier_score": round(float(brier_score_loss(temporal_y, temporal_p)), 4),
        "temporal_calibration_abs_error": round(float(abs(temporal_p.mean() - temporal_y.mean())), 4),
        "temporal_folds": temporal_folds,
    }

    final_model = build_model()
    final_model.fit(X, y)
    scored = df[["LoanID", "IsDefaulted"]].copy()
    scored["PD_Score_OOF"] = oof_probability.round(6)
    scored["PD_Score_Temporal"] = np.round(temporal_probability, 6)
    scored["PD_Score_Fitted"] = final_model.predict_proba(X)[:, 1].round(6)

    feature_names = final_model.named_steps["preprocess"].get_feature_names_out()
    coefficients = final_model.named_steps["model"].coef_[0]
    feature_importance = pd.DataFrame(
        {"feature": feature_names, "coefficient": coefficients}
    )
    feature_importance["abs_coefficient"] = feature_importance["coefficient"].abs()
    feature_importance = feature_importance.sort_values("abs_coefficient", ascending=False)

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "pd_model_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    scored.to_csv(output_dir / "pd_scores.csv", index=False)
    feature_importance.to_csv(output_dir / "pd_feature_importance.csv", index=False)
    print(json.dumps(metrics, indent=2))
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser(description="Train and evaluate the baseline PD model.")
    parser.add_argument(
        "--data",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "data" / "auto_loan_securitisation_data.csv",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "outputs" / "pd_model",
    )
    args = parser.parse_args()
    run(args.data, args.output_dir)


if __name__ == "__main__":
    main()
