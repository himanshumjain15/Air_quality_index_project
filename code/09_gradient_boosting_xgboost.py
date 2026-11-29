"""Gradient boosting and XGBoost, and one comparison of every supervised model (Part 5).

Same rows, same training / testing split, same label (Good / Moderate / Unhealthy) and the same 15 inputs as the
AdaBoost tab of Part 4. All tuning (learning rate, number of trees, tree depth, regularization) uses 5-fold
cross-validation INSIDE the training set; XGBoost additionally uses a separate validation set for early stopping.
The testing set is used once for each final model.

Input : data/clean/daily_city_air_weather_clean.csv, nb_dt_labeled_dataset.csv, dt_train.csv, dt_test.csv,
        reg_ada_results.json
Output: data/clean/gb_*.csv, xgb_*.csv, gb_xgb_results.json, images/gb_*.png, images/xgb_*.png

Run:  python code/09_gradient_boosting_xgboost.py        (about 10 minutes)
Packages: pandas, numpy, scipy, scikit-learn, xgboost, joblib, matplotlib, seaborn (Python 3.10+).
"""
import json
import warnings
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
import xgboost as xgb
from joblib import Parallel, delayed
from scipy.stats import binomtest
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import AdaBoostClassifier, GradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, log_loss, precision_score, recall_score
from sklearn.model_selection import GridSearchCV, StratifiedKFold, cross_val_score, train_test_split
from sklearn.naive_bayes import MultinomialNB
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import KBinsDiscretizer, StandardScaler
from sklearn.tree import DecisionTreeClassifier, DecisionTreeRegressor

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parents[1]
CLEAN, IMG = ROOT / "data" / "clean", ROOT / "images"
sns.set_theme(style="whitegrid", context="talk", font_scale=0.7)
SEED = 42
BLUE, ORANGE, RED, GREEN, GREY, PURPLE = "#2a6fdb", "#f28e2b", "#d1495b", "#2e9e5b", "#6b7280", "#8e44ad"
CLASSES = ["Good", "Moderate", "Unhealthy"]
CV = StratifiedKFold(5, shuffle=True, random_state=SEED)
RES = {"versions": {"xgboost": xgb.__version__}}


def save(fig, name, dpi=130):
    fig.tight_layout()
    fig.savefig(IMG / name, dpi=dpi, bbox_inches="tight")
    plt.close(fig)


def table_image(df, name, title, highlight=None, nrows=8, ncols=9):
    sample = df.head(nrows).iloc[:, :ncols].copy()
    for c in sample.columns:
        if sample[c].dtype.kind == "f":
            sample[c] = sample[c].round(2)
    fig, ax = plt.subplots(figsize=(min(2 + 1.3 * sample.shape[1], 16), 0.5 * len(sample) + 1.3))
    ax.axis("off")
    ax.set_title(title, loc="left", fontsize=11, fontweight="bold")
    t = ax.table(cellText=sample.astype(str).values, colLabels=sample.columns, loc="center", cellLoc="center")
    t.auto_set_font_size(False)
    t.set_fontsize(8)
    t.scale(1, 1.4)
    for (r, c), cell in t.get_celld().items():
        hl = highlight is not None and sample.columns[c] in highlight
        if r == 0:
            cell.set_facecolor("#fde3c8" if hl else "#e8eefc")
            cell.set_text_props(fontweight="bold")
        elif hl:
            cell.set_facecolor("#fff4e6")
    fig.tight_layout()
    fig.savefig(IMG / name, dpi=130, bbox_inches="tight")
    plt.close(fig)


def cm_panel(ax, cm, title):
    cm = np.array(cm)
    pct = cm / cm.sum(axis=1, keepdims=True).clip(min=1) * 100
    ax.imshow(pct, cmap="Blues", vmin=0, vmax=100)
    for i in range(3):
        for j in range(3):
            ax.text(j, i, f"{cm[i, j]:,}\n({pct[i, j]:.0f}%)", ha="center", va="center", fontsize=9,
                    color="white" if pct[i, j] > 55 else "black")
    ax.set_xticks(range(3))
    ax.set_yticks(range(3))
    ax.set_xticklabels(CLASSES, fontsize=9)
    ax.set_yticklabels(CLASSES, fontsize=9)
    ax.set_xlabel("Predicted")
    ax.set_ylabel("Actual")
    ax.set_title(title, fontsize=10)
    ax.grid(False)


def mc_metrics(y, p):
    cm = confusion_matrix(y, p, labels=CLASSES)
    return {"accuracy": float(accuracy_score(y, p)), "macro_f1": float(f1_score(y, p, average="macro", labels=CLASSES)),
            "recall": {c: float(recall_score(y, p, labels=[c], average=None)[0]) for c in CLASSES},
            "precision": {c: float(precision_score(y, p, labels=[c], average=None, zero_division=0)[0]) for c in CLASSES},
            "confusion": cm.tolist(), "predicted_counts": {c: int((np.asarray(p) == c).sum()) for c in CLASSES}}


# ============================================================================ data (same as the AdaBoost tab)
day = pd.read_csv(CLEAN / "daily_city_air_weather_clean.csv", parse_dates=["date"])
day.insert(0, "row_id", np.arange(len(day)))
lab = pd.read_csv(CLEAN / "nb_dt_labeled_dataset.csv")[["row_id", "label"]]
day = day.merge(lab, on="row_id", how="left")
assert day["label"].notna().all()
tr_ids = pd.read_csv(CLEAN / "dt_train.csv")["row_id"]
te_ids = pd.read_csv(CLEAN / "dt_test.csv")["row_id"]
assert len(set(tr_ids) & set(te_ids)) == 0
train = day[day["row_id"].isin(tr_ids)].reset_index(drop=True)
test = day[day["row_id"].isin(te_ids)].reset_index(drop=True)
RES["split"] = {"train_rows": int(len(train)), "test_rows": int(len(test)),
                "overlap_rows": int(len(set(train["row_id"]) & set(test["row_id"])))}
ANUM = ["temp_mean", "temp_max", "temp_min", "precip_mm", "wind_max", "solar_rad", "month"]
ACAT = ["season", "region"]


def design(df, cols=None):
    X = pd.concat([df[ANUM].reset_index(drop=True), pd.get_dummies(df[ACAT]).astype(int).reset_index(drop=True)], axis=1)
    X.columns = [str(c) for c in X.columns]
    return X if cols is None else X.reindex(columns=cols, fill_value=0)


Xtr = design(train)
Xte = design(test, Xtr.columns)
ytr, yte = train["label"].to_numpy(), test["label"].to_numpy()
cls_idx = {c: i for i, c in enumerate(CLASSES)}
ytr_i, yte_i = np.array([cls_idx[c] for c in ytr]), np.array([cls_idx[c] for c in yte])
COLS = list(Xtr.columns)
RES["columns"], RES["numeric"], RES["categorical"] = COLS, ANUM, ACAT
majority = pd.Series(ytr).mode()[0]
BASE = float((yte == majority).mean())
RES["baseline_accuracy"] = BASE
tr_t, te_t = day[day["month"] <= 9].reset_index(drop=True), day[day["month"] >= 10].reset_index(drop=True)
RES["time_holdout_rows"] = {"train": int(len(tr_t)), "test": int(len(te_t))}

for nm, X_, y_, ids in [("train", Xtr, ytr, train["row_id"]), ("test", Xte, yte, test["row_id"])]:
    pd.concat([X_, pd.Series(y_, name="label"), ids.reset_index(drop=True)], axis=1).to_csv(CLEAN / f"gb_xgb_{nm}_onehot.csv", index=False)
samp = day.sample(8, random_state=SEED)
sample_view = samp.assign(date=samp["date"].dt.strftime("%Y-%m-%d"))[["city", "date", "temp_mean", "precip_mm", "wind_max", "solar_rad", "season", "region", "label"]]
sb = train.sample(6, random_state=21)
before = sb[["season", "region"]].reset_index(drop=True)
after = design(sb, Xtr.columns)[[c for c in COLS if c.startswith(("season_", "region_"))]]
for pre, nm in [("gb", "GradientBoosting"), ("xgb", "XGBoost")]:
    table_image(sample_view, f"{pre}_01_data_sample.png", f"Sample of the {nm} data: numeric weather, two text columns (season, region) and the label",
                highlight=["label", "season", "region"])
    fig, axes = plt.subplots(1, 2, figsize=(15, 3.6), gridspec_kw={"width_ratios": [1, 3.3]})
    for ax, df, ttl in [(axes[0], before, "Before: two text columns"), (axes[1], after, "After one-hot encoding: eight 0/1 number columns")]:
        ax.axis("off")
        ax.set_title(ttl, loc="left", fontsize=11, fontweight="bold")
        t = ax.table(cellText=df.astype(str).values, colLabels=[c.replace("season_", "season=").replace("region_", "region=") for c in df.columns],
                     loc="center", cellLoc="center")
        t.auto_set_font_size(False)
        t.set_fontsize(8)
        t.scale(1, 1.5)
        for (r, c), cell in t.get_celld().items():
            if r == 0:
                cell.set_facecolor("#e8eefc")
                cell.set_text_props(fontweight="bold")
            elif df.iloc[r - 1, c] == 1 and df.dtypes.iloc[c] != object:
                cell.set_facecolor("#cfe3ff")
    save(fig, f"{pre}_02_onehot_step.png")
    table_image(pd.concat([train[["row_id"]].reset_index(drop=True), Xtr, pd.Series(ytr, name="label")], axis=1).head(8),
                f"{pre}_03_train_sample.png", f"Training set ({len(train):,} rows): first rows of the encoded data", highlight=["label"])
    table_image(pd.concat([test[["row_id"]].reset_index(drop=True), Xte, pd.Series(yte, name="label")], axis=1).head(8),
                f"{pre}_04_test_sample.png", f"Testing set ({len(test):,} rows): first rows of the encoded data", highlight=["label"])

prev = json.loads((CLEAN / "reg_ada_results.json").read_text(encoding="utf-8"))
preds = {}          # predictions on the testing set for every final model
settings = {}       # chosen settings for every final model

# ============================================================================ naive bayes (same inputs, tuned by cross-validation)


def nb_pipe(bins=5, alpha=1.0):
    ct = ColumnTransformer([("bins", KBinsDiscretizer(n_bins=bins, encode="onehot-dense", strategy="quantile",
                                                      quantile_method="averaged_inverted_cdf"), ANUM)], remainder="passthrough")
    return make_pipeline(ct, MultinomialNB(alpha=alpha))


gs = GridSearchCV(nb_pipe(), {"columntransformer__bins__n_bins": [4, 5, 8, 10], "multinomialnb__alpha": [0.1, 1.0, 10.0]},
                  cv=CV, scoring="accuracy", n_jobs=-1).fit(Xtr, ytr)
nb = gs.best_estimator_
preds["Naive Bayes"] = nb.predict(Xte)
settings["Naive Bayes"] = {"bins": int(gs.best_params_["columntransformer__bins__n_bins"]), "alpha": float(gs.best_params_["multinomialnb__alpha"]),
                           "cv_accuracy": float(gs.best_score_)}

# ============================================================================ decision tree (depth by cross-validation)
dts = {dep: cross_val_score(DecisionTreeClassifier(max_depth=dep, random_state=SEED), Xtr, ytr, cv=CV).mean() for dep in range(1, 16)}
DEPTH_DT = max(dts, key=lambda k: (round(dts[k], 5), -k))
dt = DecisionTreeClassifier(max_depth=DEPTH_DT, random_state=SEED).fit(Xtr, ytr)
preds["Decision tree"] = dt.predict(Xte)
settings["Decision tree"] = {"depth": int(DEPTH_DT), "cv_accuracy": float(dts[DEPTH_DT])}

# ============================================================================ logistic regression, three-group version
scaler = StandardScaler().fit(Xtr)
gs = GridSearchCV(LogisticRegression(max_iter=5000), {"C": [0.001, 0.01, 0.1, 1, 10, 100]}, cv=CV, scoring="neg_log_loss").fit(scaler.transform(Xtr), ytr)
C_LR = float(gs.best_params_["C"])
lr = LogisticRegression(C=C_LR, max_iter=5000).fit(scaler.transform(Xtr), ytr)
preds["Logistic regression"] = lr.predict(scaler.transform(Xte))
settings["Logistic regression"] = {"C": C_LR, "cv_logloss": float(-gs.best_score_)}

# ============================================================================ AdaBoost (chosen in Part 4)
AC = prev["ada_chosen"]
ada = AdaBoostClassifier(estimator=DecisionTreeClassifier(max_depth=AC["base_depth"]), n_estimators=AC["rounds"],
                         learning_rate=AC["learning_rate"], random_state=SEED).fit(Xtr, ytr)
preds["AdaBoost"] = ada.predict(Xte)
settings["AdaBoost"] = {"base_depth": AC["base_depth"], "learning_rate": AC["learning_rate"], "rounds": AC["rounds"], "cv_accuracy": AC["cv_accuracy"]}

# ============================================================================ GRADIENT BOOSTING (scikit-learn)
GB_TREES = 400
GB_DEPTHS, GB_LRS = [2, 3, 4], [0.05, 0.1, 0.3]


def gb_fold(depth, lr_, a, b):
    m = GradientBoostingClassifier(n_estimators=GB_TREES, learning_rate=lr_, max_depth=depth, subsample=0.8, random_state=SEED)
    m.fit(Xtr.iloc[a], ytr[a])
    cls = m.classes_
    va, vl, tl = [], [], []
    for p in m.staged_predict_proba(Xtr.iloc[b]):
        va.append(float((cls[p.argmax(1)] == ytr[b]).mean()))
        vl.append(log_loss(ytr[b], p, labels=cls))
    for p in m.staged_predict_proba(Xtr.iloc[a]):
        tl.append(log_loss(ytr[a], p, labels=cls))
    return np.array(va), np.array(vl), np.array(tl)


jobs = [(d, l, a, b) for d in GB_DEPTHS for l in GB_LRS for a, b in CV.split(Xtr, ytr)]
out = Parallel(n_jobs=-1)(delayed(gb_fold)(*j) for j in jobs)
gb_acc, gb_vll, gb_tll = {}, {}, {}
for (d, l, a, b), (va, vl, tl) in zip(jobs, out):
    gb_acc.setdefault((d, l), []).append(va)
    gb_vll.setdefault((d, l), []).append(vl)
    gb_tll.setdefault((d, l), []).append(tl)
gb_acc = {k: np.mean(v, axis=0) for k, v in gb_acc.items()}
gb_vll = {k: np.mean(v, axis=0) for k, v in gb_vll.items()}
gb_tll = {k: np.mean(v, axis=0) for k, v in gb_tll.items()}
gb_best = {k: (int(np.argmax(v)) + 1, float(v.max())) for k, v in gb_acc.items()}
gbk = max(gb_best, key=lambda k: (round(gb_best[k][1], 5), -gb_best[k][0]))
GD, GL, GN = gbk[0], gbk[1], gb_best[gbk][0]
RES["gb_grid"] = [{"depth": k[0], "learning_rate": k[1], "best_trees": v[0], "cv_accuracy": v[1],
                   "best_trees_by_logloss": int(np.argmin(gb_vll[k])) + 1, "min_validation_logloss": float(gb_vll[k].min()),
                   "final_validation_logloss": float(gb_vll[k][-1]), "final_training_logloss": float(gb_tll[k][-1])} for k, v in gb_best.items()]
RES["gb_chosen"] = {"depth": GD, "learning_rate": GL, "trees": GN, "cv_accuracy": gb_best[gbk][1], "subsample": 0.8, "max_trees_searched": GB_TREES}
gb = GradientBoostingClassifier(n_estimators=GN, learning_rate=GL, max_depth=GD, subsample=0.8, random_state=SEED).fit(Xtr, ytr)
preds["Gradient boosting"] = gb.predict(Xte)
settings["Gradient boosting"] = {"depth": GD, "learning_rate": GL, "trees": GN, "cv_accuracy": gb_best[gbk][1]}
RES["gb_train_accuracy"] = float(gb.score(Xtr, ytr))
gb_imp = pd.Series(gb.feature_importances_, index=COLS).sort_values(ascending=False)
RES["gb_importance"] = {k: float(v) for k, v in gb_imp.items()}

trees_x = np.arange(1, GB_TREES + 1)
fig, axes = plt.subplots(1, 3, figsize=(17, 4.7))
for lr_, col in zip(GB_LRS, ["#a8c4f0", "#6e9fe6", "#16408c"]):
    axes[0].plot(trees_x, gb_acc[(GD, lr_)] * 100, color=col, lw=2, label=f"learning rate {lr_}")
    axes[0].scatter([gb_best[(GD, lr_)][0]], [gb_best[(GD, lr_)][1] * 100], color=col, s=55, zorder=5, edgecolor="k")
    axes[1].plot(trees_x, gb_vll[(GD, lr_)], color=col, lw=2, label=f"validation, learning rate {lr_}")
    axes[1].plot(trees_x, gb_tll[(GD, lr_)], color=col, lw=1.5, ls="--", label=f"training, learning rate {lr_}")
for d_, col in zip(GB_DEPTHS, [GREY, ORANGE, BLUE]):
    axes[2].plot(trees_x, gb_acc[(d_, GL)] * 100, color=col, lw=2, label=f"tree depth {d_}")
    axes[2].scatter([gb_best[(d_, GL)][0]], [gb_best[(d_, GL)][1] * 100], color=col, s=55, zorder=5, edgecolor="k")
axes[0].axhline(BASE * 100, color="k", ls=":", lw=1)
axes[2].axhline(BASE * 100, color="k", ls=":", lw=1)
axes[0].set_title(f"Validation accuracy: learning rate (depth {GD})", fontsize=10)
axes[1].set_title(f"Loss as trees are added (depth {GD}): solid = validation, dashed = training", fontsize=10)
axes[2].set_title(f"Validation accuracy: tree depth (learning rate {GL})", fontsize=10)
axes[0].set_ylabel("Validation accuracy (5-fold cross-validation, %)")
axes[1].set_ylabel("Log loss (lower is better)")
axes[2].set_ylabel("Validation accuracy (5-fold cross-validation, %)")
for ax in axes:
    ax.set_xlabel("Number of trees")
axes[0].legend(fontsize=8, loc="lower right")
axes[2].legend(fontsize=8, loc="lower right")
axes[1].legend(fontsize=7, loc="upper right", ncol=1)
save(fig, "gb_05_validation_curves.png")

heat = np.array([[gb_best[(d_, l_)][1] * 100 for l_ in GB_LRS] for d_ in GB_DEPTHS])
fig, ax = plt.subplots(figsize=(6.6, 3.5))
sns.heatmap(heat, annot=[[f"{gb_best[(d_, l_)][1] * 100:.1f}%\n({gb_best[(d_, l_)][0]} trees)" for l_ in GB_LRS] for d_ in GB_DEPTHS], fmt="", cmap="Blues",
            xticklabels=[str(l_) for l_ in GB_LRS], yticklabels=[f"depth {d_}" for d_ in GB_DEPTHS], cbar_kws={"label": "Best validation accuracy (%)"}, ax=ax, annot_kws={"fontsize": 8})
ax.set_xlabel("Learning rate")
ax.set_ylabel("Tree depth")
ax.set_title("Grid searched by cross-validation on the training set", fontsize=10)
save(fig, "gb_06_grid.png")

# ============================================================================ XGBOOST
XGB_LRS, XGB_DEPTHS, XGB_LAMBDAS, XGB_GAMMAS = [0.05, 0.1, 0.3], [3, 4, 6], [1.0, 10.0], [0.0, 2.0]
XGB_MAX, XGB_PATIENCE = 800, 30


def xgb_model(lr_, depth, lam, gam, seed=SEED):
    return xgb.XGBClassifier(objective="multi:softprob", n_estimators=XGB_MAX, learning_rate=lr_, max_depth=depth, reg_lambda=lam, gamma=gam,
                             subsample=0.8, colsample_bytree=0.8, tree_method="hist", eval_metric=["merror", "mlogloss"],
                             early_stopping_rounds=XGB_PATIENCE, n_jobs=1, random_state=seed, verbosity=0)


def xgb_fold(lr_, depth, lam, gam, a, b):
    m = xgb_model(lr_, depth, lam, gam)
    m.fit(Xtr.iloc[a], ytr_i[a], eval_set=[(Xtr.iloc[b], ytr_i[b])], verbose=False)
    ev = m.evals_result()["validation_0"]
    me, ml = np.array(ev["merror"]), np.array(ev["mlogloss"])
    bi = int(np.argmin(ml))
    return {"acc": float(1 - me[bi]), "best_round": bi + 1, "merror": me, "mlogloss": ml}


xjobs = [(l, d, lam, g, a, b) for l in XGB_LRS for d in XGB_DEPTHS for lam in XGB_LAMBDAS for g in XGB_GAMMAS for a, b in CV.split(Xtr, ytr)]
xout = Parallel(n_jobs=-1)(delayed(xgb_fold)(*j) for j in xjobs)
xres = {}
for (l, d, lam, g, a, b), r in zip(xjobs, xout):
    xres.setdefault((l, d, lam, g), []).append(r)
xscore = {k: {"cv_accuracy": float(np.mean([r["acc"] for r in v])), "best_round": float(np.mean([r["best_round"] for r in v]))} for k, v in xres.items()}
xk = max(xscore, key=lambda k: (round(xscore[k]["cv_accuracy"], 5), -xscore[k]["best_round"]))
XL, XD, XLAM, XG = xk
RES["xgb_grid"] = [{"learning_rate": k[0], "max_depth": k[1], "reg_lambda": k[2], "gamma": k[3], "cv_accuracy": v["cv_accuracy"], "mean_best_round": v["best_round"]}
                   for k, v in xscore.items()]
RES["xgb_chosen"] = {"learning_rate": XL, "max_depth": XD, "reg_lambda": XLAM, "gamma": XG, "cv_accuracy": xscore[xk]["cv_accuracy"],
                     "mean_best_round_in_cv": xscore[xk]["best_round"], "subsample": 0.8, "colsample_bytree": 0.8,
                     "early_stopping_rounds": XGB_PATIENCE, "max_rounds_allowed": XGB_MAX}

# final model: a validation set (15% of the training rows, disjoint from the rest) is used for early stopping
fit_idx, val_idx = train_test_split(np.arange(len(Xtr)), test_size=0.15, stratify=ytr, random_state=SEED)
assert len(set(fit_idx) & set(val_idx)) == 0
RES["xgb_validation_split"] = {"fit_rows": int(len(fit_idx)), "validation_rows": int(len(val_idx)), "overlap_rows": 0}
xm = xgb_model(XL, XD, XLAM, XG)
xm.fit(Xtr.iloc[fit_idx], ytr_i[fit_idx], eval_set=[(Xtr.iloc[fit_idx], ytr_i[fit_idx]), (Xtr.iloc[val_idx], ytr_i[val_idx])], verbose=False)
ev = xm.evals_result()
BEST_IT = int(xm.best_iteration) + 1
RES["xgb_final"] = {"best_round": BEST_IT, "rounds_run": int(len(ev["validation_1"]["mlogloss"])),
                    "validation_accuracy_at_best": float(1 - ev["validation_1"]["merror"][BEST_IT - 1]),
                    "validation_logloss_at_best": float(ev["validation_1"]["mlogloss"][BEST_IT - 1])}
preds["XGBoost"] = np.array(CLASSES)[xm.predict(Xte)]
settings["XGBoost"] = {"learning_rate": XL, "max_depth": XD, "reg_lambda": XLAM, "gamma": XG, "rounds": BEST_IT, "cv_accuracy": xscore[xk]["cv_accuracy"]}
imp_gain = pd.Series(xm.get_booster().get_score(importance_type="gain")).reindex(COLS).fillna(0.0)
imp_gain = (imp_gain / imp_gain.sum()).sort_values(ascending=False)
RES["xgb_importance_gain"] = {k: float(v) for k, v in imp_gain.items()}

# ---- XGBoost figures
fig, axes = plt.subplots(1, 2, figsize=(13, 4.6))
for l_, col in zip(XGB_LRS, ["#a8c4f0", "#6e9fe6", "#16408c"]):
    rs = xres[(l_, XD, XLAM, XG)]
    L = max(len(r["merror"]) for r in rs)
    pad = lambda arr: np.concatenate([arr, np.full(L - len(arr), arr[-1])])
    me = np.mean([pad(r["merror"]) for r in rs], axis=0)
    ml = np.mean([pad(r["mlogloss"]) for r in rs], axis=0)
    br = int(round(np.mean([r["best_round"] for r in rs])))
    axes[0].plot(np.arange(1, L + 1), (1 - me) * 100, color=col, lw=2, label=f"learning rate {l_}")
    axes[0].scatter([br], [(1 - me[min(br, L) - 1]) * 100], color=col, s=55, zorder=5, edgecolor="k")
    axes[1].plot(np.arange(1, L + 1), ml, color=col, lw=2, label=f"learning rate {l_}")
    axes[1].scatter([br], [ml[min(br, L) - 1]], color=col, s=55, zorder=5, edgecolor="k")
axes[0].axhline(BASE * 100, color="k", ls=":", lw=1)
axes[0].set_ylabel("Validation accuracy (5-fold cross-validation, %)")
axes[1].set_ylabel("Validation log loss (lower is better)")
axes[0].set_title(f"Accuracy as rounds are added (depth {XD}, lambda {XLAM:g}, gamma {XG:g})", fontsize=10)
axes[1].set_title("Loss as rounds are added; curves end where early stopping fired", fontsize=10)
for ax in axes:
    ax.set_xlabel("Boosting rounds (trees)")
    ax.legend(fontsize=8)
save(fig, "xgb_05_validation_curves.png")

fig, axes = plt.subplots(1, 2, figsize=(13, 3.8))
h1 = np.array([[max(xscore[(XL, d, XLAM, XG)]["cv_accuracy"] for _ in [0]) if False else xscore[(l_, d, XLAM, XG)]["cv_accuracy"] * 100 for l_ in XGB_LRS] for d in XGB_DEPTHS])
sns.heatmap(h1, annot=True, fmt=".1f", cmap="Blues", xticklabels=[str(l_) for l_ in XGB_LRS], yticklabels=[f"depth {d}" for d in XGB_DEPTHS],
            cbar_kws={"label": "Validation accuracy (%)"}, ax=axes[0], annot_kws={"fontsize": 9})
axes[0].set_xlabel("Learning rate")
axes[0].set_title(f"Learning rate and depth (lambda {XLAM:g}, gamma {XG:g})", fontsize=10)
h2 = np.array([[xscore[(XL, XD, lam, g)]["cv_accuracy"] * 100 for g in XGB_GAMMAS] for lam in XGB_LAMBDAS])
sns.heatmap(h2, annot=True, fmt=".2f", cmap="Blues", xticklabels=[f"gamma {g:g}" for g in XGB_GAMMAS], yticklabels=[f"lambda {lam:g}" for lam in XGB_LAMBDAS],
            cbar_kws={"label": "Validation accuracy (%)"}, ax=axes[1], annot_kws={"fontsize": 9})
axes[1].set_title(f"Regularization (learning rate {XL}, depth {XD})", fontsize=10)
save(fig, "xgb_06_grid.png")

fig, ax = plt.subplots(figsize=(7.6, 4.8))
imp = imp_gain.sort_values()
ax.barh(imp.index, imp.values * 100, color=BLUE)
ax.set_xlabel("Share of total gain (%)")
ax.set_title("Which inputs XGBoost relies on (gain importance)", fontsize=11)
ax.grid(axis="y", visible=False)
save(fig, "xgb_08_importance.png")

# early-stopping picture from the final fit
fig, ax = plt.subplots(figsize=(8.2, 4.8))
rr = np.arange(1, len(ev["validation_1"]["mlogloss"]) + 1)
ax.plot(rr, ev["validation_0"]["mlogloss"], color=BLUE, lw=2, label="Training rows (used to build the trees)")
ax.plot(rr, ev["validation_1"]["mlogloss"], color=RED, lw=2, label="Validation rows (used to decide when to stop)")
ax.axvline(BEST_IT, color="k", ls="--")
ax.text(BEST_IT - 4, ax.get_ylim()[0] + 0.04 * (ax.get_ylim()[1] - ax.get_ylim()[0]), f"best round {BEST_IT}", fontsize=10, ha="right",
        bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="none", alpha=0.9))
ax.annotate(f"stopped {XGB_PATIENCE} rounds later", xy=(rr[-1], ev["validation_1"]["mlogloss"][-1]), xytext=(rr[-1] * 0.45, ax.get_ylim()[1] * 0.78),
            arrowprops=dict(arrowstyle="->", color=GREY), fontsize=9)
ax.set_xlabel("Boosting rounds (trees)")
ax.set_ylabel("Log loss (lower is better)")
ax.set_title("Early stopping: training loss keeps falling, validation loss stops improving", fontsize=11)
ax.legend(fontsize=9, loc="upper right")
save(fig, "xgb_00c_early_stopping.png")

# ============================================================================ comparison of every supervised model
ORDER = ["Naive Bayes", "Decision tree", "Logistic regression", "AdaBoost", "Gradient boosting", "XGBoost"]
RES["models"] = {m: mc_metrics(yte, preds[m]) for m in ORDER}
RES["settings"] = settings
RES["models_part_tabs"] = {"note": "Naive Bayes (weather only, binned) 50.1% and tuned decision tree (weather only) 65.2% were reported on the Part 3 tabs"}
correct = {m: (preds[m] == yte) for m in ORDER}
rng = np.random.default_rng(SEED)
boot_idx = [rng.integers(0, len(yte), len(yte)) for _ in range(2000)]
RES["accuracy_ci95"] = {m: [float(np.percentile([correct[m][i].mean() for i in boot_idx], 2.5) * 100),
                             float(np.percentile([correct[m][i].mean() for i in boot_idx], 97.5) * 100)] for m in ORDER}
ranked = sorted(ORDER, key=lambda m: -RES["models"][m]["accuracy"])
RES["ranking_by_accuracy"] = ranked
best_m, second_m = ranked[0], ranked[1]


def paired(m1, m2):
    a_only, b_only = int((correct[m1] & ~correct[m2]).sum()), int((~correct[m1] & correct[m2]).sum())
    diff = [(correct[m1][i].mean() - correct[m2][i].mean()) * 100 for i in boot_idx]
    return {"first": m1, "second": m2, "first_only_correct": a_only, "second_only_correct": b_only,
            "mcnemar_p": float(binomtest(min(a_only, b_only), a_only + b_only, 0.5).pvalue) if a_only + b_only else 1.0,
            "difference_points": float((correct[m1].mean() - correct[m2].mean()) * 100),
            "difference_ci95": [float(np.percentile(diff, 2.5)), float(np.percentile(diff, 97.5))]}


RES["best_vs_second"] = paired(best_m, second_m)
RES["best_vs_decision_tree"] = paired(best_m, "Decision tree")
RES["gb_vs_adaboost"] = paired("Gradient boosting", "AdaBoost")
RES["xgb_vs_gb"] = paired("XGBoost", "Gradient boosting")
RES["pairwise_p_values"] = {f"{a}|{b}": paired(a, b)["mcnemar_p"] for i, a in enumerate(ORDER) for b in ORDER[i + 1:]}

# time-based holdout: fit on January to September, test on October to December
Xa, ya = design(tr_t), tr_t["label"].to_numpy()
Xb = design(te_t, Xa.columns)
yb = te_t["label"].to_numpy()
maj_t = pd.Series(ya).mode()[0]
th = {"baseline_accuracy": float((yb == maj_t).mean())}
th["Naive Bayes"] = mc_metrics(yb, nb_pipe(settings["Naive Bayes"]["bins"], settings["Naive Bayes"]["alpha"]).fit(Xa, ya).predict(Xb))
th["Decision tree"] = mc_metrics(yb, DecisionTreeClassifier(max_depth=DEPTH_DT, random_state=SEED).fit(Xa, ya).predict(Xb))
sc_t = StandardScaler().fit(Xa)
th["Logistic regression"] = mc_metrics(yb, LogisticRegression(C=C_LR, max_iter=5000).fit(sc_t.transform(Xa), ya).predict(sc_t.transform(Xb)))
th["AdaBoost"] = mc_metrics(yb, AdaBoostClassifier(estimator=DecisionTreeClassifier(max_depth=AC["base_depth"]), n_estimators=AC["rounds"],
                                                    learning_rate=AC["learning_rate"], random_state=SEED).fit(Xa, ya).predict(Xb))
th["Gradient boosting"] = mc_metrics(yb, GradientBoostingClassifier(n_estimators=GN, learning_rate=GL, max_depth=GD, subsample=0.8, random_state=SEED).fit(Xa, ya).predict(Xb))
fi, vi = train_test_split(np.arange(len(Xa)), test_size=0.15, stratify=ya, random_state=SEED)
ya_i = np.array([cls_idx[c] for c in ya])
xt = xgb_model(XL, XD, XLAM, XG).fit(Xa.iloc[fi], ya_i[fi], eval_set=[(Xa.iloc[vi], ya_i[vi])], verbose=False)
th["XGBoost"] = mc_metrics(yb, np.array(CLASSES)[xt.predict(Xb)])
RES["time_holdout"] = th

# ---- comparison figures
fig, axes = plt.subplots(1, 3, figsize=(15.5, 4.6))
cols_ = [GREY, GREY, GREY, ORANGE, BLUE, PURPLE]
short = ["Naive\nBayes", "Decision\ntree", "Logistic\nregression", "AdaBoost", "Gradient\nboosting", "XGBoost"]
for ax, key, ttl, scale in [(axes[0], "accuracy", "Accuracy (%)", 100), (axes[1], "macro_f1", "Macro-F1 (0 to 1)", 1), (axes[2], "recall", "Share of Unhealthy days found (%)", 100)]:
    vals = [(RES["models"][m]["recall"]["Unhealthy"] if key == "recall" else RES["models"][m][key]) * scale for m in ORDER]
    bars = ax.bar(short, vals, color=cols_)
    for b_, v in zip(bars, vals):
        ax.text(b_.get_x() + b_.get_width() / 2, v + (0.6 if scale == 100 else 0.008), f"{v:.1f}" if scale == 100 else f"{v:.2f}", ha="center", fontsize=9)
    ax.set_title(ttl, fontsize=10)
    ax.grid(axis="x", visible=False)
    ax.tick_params(axis="x", labelsize=8)
    if key == "accuracy":
        ax.axhline(BASE * 100, color="k", ls=":", lw=1)
        ax.set_ylim(50, 70)
    elif key == "macro_f1":
        ax.set_ylim(0, 0.65)
    else:
        ax.set_ylim(0, 85)
fig.suptitle("All six supervised methods on the same 4,015 testing days (dotted line: always answering Moderate)", fontsize=11, y=1.03)
save(fig, "xgb_09_all_models.png")

fig, axes = plt.subplots(1, 2, figsize=(10.5, 4.6))
cm_panel(axes[0], RES["models"]["Gradient boosting"]["confusion"], f"Gradient boosting\naccuracy {RES['models']['Gradient boosting']['accuracy']:.1%}, macro-F1 {RES['models']['Gradient boosting']['macro_f1']:.2f}")
cm_panel(axes[1], RES["models"]["AdaBoost"]["confusion"], f"AdaBoost (Part 4)\naccuracy {RES['models']['AdaBoost']['accuracy']:.1%}, macro-F1 {RES['models']['AdaBoost']['macro_f1']:.2f}")
fig.suptitle("Confusion matrices on the testing set", fontsize=11, y=1.03)
save(fig, "gb_07_confusion_matrices.png")
fig, ax = plt.subplots(figsize=(5.6, 4.6))
cm_panel(ax, RES["models"]["XGBoost"]["confusion"], f"XGBoost\naccuracy {RES['models']['XGBoost']['accuracy']:.1%}, macro-F1 {RES['models']['XGBoost']['macro_f1']:.2f}")
save(fig, "xgb_07_confusion_matrix.png")

fig, ax = plt.subplots(figsize=(7.6, 4.8))
imp = gb_imp.sort_values()
ax.barh(imp.index, imp.values * 100, color=BLUE)
ax.set_xlabel("Share of total importance (%)")
ax.set_title("Which inputs the gradient boosting relies on", fontsize=11)
ax.grid(axis="y", visible=False)
save(fig, "gb_08_importance.png")

# ============================================================================ explanatory figures with real data
# --- gradient boosting as a running sum of small trees (regression on one input, squared-error loss)
rs = np.random.default_rng(3)
sub = train.sample(900, random_state=5)
fit_s, hold_s = sub.iloc[:300], sub.iloc[300:]
xs_f, ys_f = fit_s[["temp_mean"]].to_numpy(), fit_s["ozone_max"].to_numpy()
xs_h, ys_h = hold_s[["temp_mean"]].to_numpy(), hold_s["ozone_max"].to_numpy()
NU, SHOW = 0.3, [0, 1, 5, 50]
grid_x = np.linspace(-15, 38, 300).reshape(-1, 1)
F_f, F_h, F_g = np.full(len(ys_f), ys_f.mean()), np.full(len(ys_h), ys_f.mean()), np.full(len(grid_x), ys_f.mean())
snap = {}
steps = []
for m in range(0, 51):
    resid = ys_f - F_f
    t_ = DecisionTreeRegressor(max_depth=2, random_state=0).fit(xs_f, resid)
    if m in SHOW:
        snap[m] = {"F_g": F_g.copy(), "F_f": F_f.copy(), "rmse_hold": float(np.sqrt(np.mean((ys_h - F_h) ** 2))),
                   "rmse_fit": float(np.sqrt(np.mean(resid ** 2))), "next": t_.predict(grid_x) * NU, "resid": resid.copy()}
    if m == 0:
        ex_idx = np.argsort(xs_f[:, 0])[[10, 70, 140, 210, 290]]
        steps = {"x": xs_f[ex_idx, 0], "y": ys_f[ex_idx], "F0": F_f[ex_idx].copy(), "resid0": resid[ex_idx].copy(), "leaf": t_.predict(xs_f[ex_idx]),
                 "F1": F_f[ex_idx] + NU * t_.predict(xs_f[ex_idx])}
        steps["resid1"] = ys_f[ex_idx] - steps["F1"]
    F_f = F_f + NU * t_.predict(xs_f)
    F_h = F_h + NU * t_.predict(xs_h)
    F_g = F_g + NU * t_.predict(grid_x)
RES["gb_toy"] = {"learning_rate": NU, "tree_depth": 2, "fit_points": 300, "holdout_points": 600, "target": "ozone_max", "input": "temp_mean",
                 "rmse_holdout": {str(k): snap[k]["rmse_hold"] for k in SHOW}, "rmse_fit": {str(k): snap[k]["rmse_fit"] for k in SHOW},
                 "example_rows": [{"temp_mean": float(steps["x"][i]), "ozone": float(steps["y"][i]), "F0": float(steps["F0"][i]), "residual0": float(steps["resid0"][i]),
                                   "leaf_value": float(steps["leaf"][i]), "F1": float(steps["F1"][i]), "residual1": float(steps["resid1"][i])} for i in range(5)]}
fig, axes = plt.subplots(2, 4, figsize=(17, 7.4), sharex=True)
for j, m in enumerate(SHOW):
    ax = axes[0, j]
    ax.scatter(xs_f[:, 0], ys_f, s=10, color=GREY, alpha=0.45)
    ax.plot(grid_x[:, 0], snap[m]["F_g"], color=RED, lw=2.5)
    ax.set_title(f"After {m} tree{'s' if m != 1 else ''}: error on new days {snap[m]['rmse_hold']:.1f}", fontsize=10)
    ax.set_ylabel("Peak ozone (ug/m3)" if j == 0 else "")
    ax2 = axes[1, j]
    ax2.scatter(xs_f[:, 0], snap[m]["resid"], s=10, color=BLUE, alpha=0.5)
    ax2.plot(grid_x[:, 0], snap[m]["next"], color=ORANGE, lw=2.5)
    ax2.axhline(0, color="k", lw=0.8)
    ax2.set_title("Left-over errors (blue) and the next tree (orange)", fontsize=9)
    ax2.set_xlabel("Mean daily temperature (C)")
    ax2.set_ylabel("Actual minus predicted" if j == 0 else "")
fig.suptitle("Gradient boosting as a running sum of small trees: every new tree is fitted to the errors left by the sum so far (300 real days, learning rate 0.3)", fontsize=11, y=1.01)
save(fig, "gb_00a_running_sum.png")

zz = np.linspace(-6, 6, 300)
sig = 1 / (1 + np.exp(-zz))
fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.5))
ax = axes[0]
ax.plot(zz, 0.5 * (1 - zz) ** 2, color=BLUE, lw=2.5, label="Loss  L = 1/2 (y - F)^2   (here y = 1)")
ax.plot(zz, 1 - zz, color=RED, lw=2.5, label="Negative gradient  -dL/dF = y - F  (the ordinary residual)")
ax.axhline(0, color="k", lw=0.8)
ax.set_ylim(-6, 14)
ax.set_xlabel("Current prediction F")
ax.set_title("Squared-error loss: the negative gradient is the residual", fontsize=10)
ax.legend(fontsize=8, loc="upper right")
ax = axes[1]
ax.plot(zz, np.log(1 + np.exp(-zz)), color=BLUE, lw=2.5, label="Loss for a day that is Unhealthy (y = 1)")
ax.plot(zz, np.log(1 + np.exp(zz)), color=BLUE, lw=2.5, ls="--", label="Loss for a day that is not (y = 0)")
ax.plot(zz, 1 - sig, color=RED, lw=2.5, label="Negative gradient, y = 1:  1 - p")
ax.plot(zz, 0 - sig, color=RED, lw=2.5, ls="--", label="Negative gradient, y = 0:  0 - p")
ax.axhline(0, color="k", lw=0.8)
ax.set_xlabel("Current score F  (probability p = 1 / (1 + e^-F))")
ax.set_ylim(-1.2, 6)
ax.set_title("Classification (log loss): the negative gradient is  y - p", fontsize=10)
ax.legend(fontsize=8, loc="upper right")
save(fig, "gb_00b_loss_gradient.png")

# --- XGBoost: split gain with a regularized objective (first round, Unhealthy yes/no, real training days)
yb_ = (train["aqi_max"] >= 101).astype(int).to_numpy()
p0 = float(yb_.mean())
g_i, h_i = p0 - yb_, np.full(len(yb_), p0 * (1 - p0))
xs_ = train["temp_max"].to_numpy()
order_ = np.argsort(xs_)
xs_sorted, g_s, h_s = xs_[order_], g_i[order_], h_i[order_]
cumG, cumH = np.cumsum(g_s), np.cumsum(h_s)
Gt, Ht = cumG[-1], cumH[-1]
cuts = np.unique(np.quantile(xs_, np.linspace(0.02, 0.98, 97)))
GL_, HL_ = np.array([g_s[xs_sorted <= c].sum() for c in cuts]), np.array([h_s[xs_sorted <= c].sum() for c in cuts])
GR_, HR_ = Gt - GL_, Ht - HL_


def gain(lam):
    return 0.5 * (GL_ ** 2 / (HL_ + lam) + GR_ ** 2 / (HR_ + lam) - Gt ** 2 / (Ht + lam))


g1 = gain(1.0)
bi_ = int(np.argmax(g1))
GAMMAS = [0.0, float(0.5 * g1.max()), float(1.5 * g1.max())]
RES["xgb_gain_example"] = {"base_probability": p0, "G_total": float(Gt), "H_total": float(Ht), "best_threshold_temp_max": float(cuts[bi_]),
                           "max_gain_lambda1": float(g1.max()), "gain_lambda_0": float(gain(0.0).max()), "gain_lambda_1000": float(gain(1000.0).max()),
                           "gain_lambda_5000": float(gain(5000.0).max()), "gammas_shown": GAMMAS, "days": int(len(yb_))}
fig, ax = plt.subplots(figsize=(8.8, 4.9))
for lam, col, ls in [(1.0, BLUE, "-"), (1000.0, ORANGE, "-"), (5000.0, RED, "-")]:
    ax.plot(cuts, gain(lam), color=col, lw=2.4, ls=ls, label=f"lambda = {lam:g}")
for gv, ls_ in zip(GAMMAS[1:], [":", "--"]):
    ax.axhline(gv, color=GREY, ls=ls_, lw=1.4)
    ax.text(cuts[-1], gv + g1.max() * 0.025, f"a penalty gamma = {gv:.0f}: splits whose gain is below this line are pruned", fontsize=8, color=GREY, ha="right",
            bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="none", alpha=0.9))
ax.scatter([cuts[bi_]], [g1[bi_]], color="k", zorder=5)
ax.annotate(f"best question: high temperature <= {cuts[bi_]:.1f} C?", xy=(cuts[bi_], g1[bi_]), xytext=(1.0, g1.max() * 0.62),
            arrowprops=dict(arrowstyle="->", color="k"), fontsize=9)
ax.set_xlabel("Candidate question: is the maximum temperature at most this value (C)?")
ax.set_ylabel("Gain of the split (regularized objective)")
ax.set_title("XGBoost scores every possible split with a gain that lambda and gamma reduce", fontsize=11)
ax.legend(fontsize=9, loc="upper left")
save(fig, "xgb_00a_gain_curves.png")

hs = train[(train["temp_max"] >= 30) & (train["solar_rad"] >= 24)]
leaf_big = (hs["aqi_max"] >= 101).astype(int).to_numpy()
_u, _n = hs[hs["aqi_max"] >= 101], hs[hs["aqi_max"] < 101]
leaf_small = (pd.concat([_u.sample(4, random_state=1), _n.sample(4, random_state=1)])["aqi_max"] >= 101).astype(int).to_numpy()
leaf_tiny = (pd.concat([_u.sample(2, random_state=4), _n.sample(1, random_state=4)])["aqi_max"] >= 101).astype(int).to_numpy()
lams = np.linspace(0, 20, 200)
fig, ax = plt.subplots(figsize=(8.4, 4.7))
RES["xgb_leaf_example"] = {}
for nm, arr, col in [(f"large leaf ({len(leaf_big):,} days)", leaf_big, BLUE), (f"small leaf ({len(leaf_small)} days, {int(leaf_small.sum())} unhealthy)", leaf_small, ORANGE), (f"tiny leaf ({len(leaf_tiny)} days, {int(leaf_tiny.sum())} unhealthy)", leaf_tiny, RED)]:
    G, H = float((p0 - arr).sum()), float(len(arr) * p0 * (1 - p0))
    ax.plot(lams, -G / (H + lams), color=col, lw=2.5, label=nm)
    RES["xgb_leaf_example"][nm] = {"unhealthy_days": int(arr.sum()), "weight_lambda0": float(-G / H), "weight_lambda1": float(-G / (H + 1)), "weight_lambda10": float(-G / (H + 10))}
ax.set_xlabel("Penalty on large leaf weights (lambda)")
ax.set_ylabel("Leaf weight  w = -G / (H + lambda)")
ax.set_title("A larger lambda pulls the leaf values of small leaves toward zero", fontsize=11)
ax.legend(fontsize=9)
save(fig, "xgb_00b_leaf_shrinkage.png")

(CLEAN / "gb_xgb_results.json").write_text(json.dumps(RES, indent=2, default=str), encoding="utf-8")

# ---------------------------------------------------------------- console summary
print("baseline", round(BASE, 4))
for m in ORDER:
    r = RES["models"][m]
    print(f"{m:20s} acc {r['accuracy']:.4f} F1 {r['macro_f1']:.3f} unh recall {r['recall']['Unhealthy']:.3f} prec {r['precision']['Unhealthy']:.3f} CI {RES['accuracy_ci95'][m]}", settings[m])
print("GB chosen", RES["gb_chosen"])
print("XGB chosen", RES["xgb_chosen"], RES["xgb_final"])
print("best vs second", RES["best_vs_second"])
print("gb vs ada", RES["gb_vs_adaboost"])
print("xgb vs gb", RES["xgb_vs_gb"])
print("time holdout", {m: round(th[m]["accuracy"], 3) for m in ORDER}, "base", round(th["baseline_accuracy"], 3))
