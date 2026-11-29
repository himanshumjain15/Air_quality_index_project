"""Checks the built site against the written requirements of the final project part (run after build_site.py).

Run:  python code/check_part5.py
"""
import html
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
FAILS = []


def chk(label, ok):
    print(("PASS " if ok else "FAIL ") + label)
    if not ok:
        FAILS.append(label)


def read(f):
    return (ROOT / f).read_text(encoding="utf-8")


def sec(t, a, b=None):
    s = t.split(f"<h2>{a}")[1]
    return s.split(f"<h2>{b}")[0] if b else s


def plain(h):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h))).lower()


main = lambda t: re.search(r"<main>(.*?)</main>", t, flags=re.S).group(1)
paras = lambda t: [p for p in re.findall(r"<p>(.*?)</p>", t, flags=re.S) if len(plain(p)) > 200]

print("== Introduction")
I = main(read("introduction.html"))
QA_MARK = 'id="qa"'
BEFORE_QA = paras(I.split(QA_MARK)[0])
chk("at least 5 paragraphs before the Q&A (%d)" % len(BEFORE_QA), len(BEFORE_QA) >= 5)
chk("subheading Q&A exists", "<h2>Q&amp;A</h2>" in I)
qa = I.split('id="qa"')[1].split("</section>")[0]
N_Q = len(re.findall(r"<h3>", qa))
N_QA = len(re.findall(r"<h3>.*?</h3>\s*<p>", qa, flags=re.S))
chk("ten questions with answers (%d questions, %d answers)" % (N_Q, N_QA), N_Q == 10 and N_QA == 10)
chk("states which answers are partial and why", "questions 5 and 10 could be answered only in part" in plain(qa))

for tab, name, pre in [("gradientboosting.html", "GradientBoosting", "gb"), ("xgboost.html", "XGBoost", "xgb")]:
    T = read(tab)
    print(f"== {name}")
    ov, dp, cd, rs, cn = sec(T, "Overview", "Data Prep"), sec(T, "Data Prep", "Code"), sec(T, "Code", "Results"), sec(T, "Results", "Conclusions"), sec(T, "Conclusions")
    chk(f"overview has at least 2 images ({ov.count('<img')})", ov.count("<img") >= 2)
    chk("data prep: sample, train and test images", all(f"{pre}_0{i}" in dp for i in (1, 3, 4)))
    chk("data prep: labeled, disjoint, categorical columns handled", all(k in plain(dp) for k in ["labeled data", "disjoint", "one-hot", "columns used"]))
    chk("data prep: links to data files", "gb_xgb_train_onehot.csv" in dp and "ada_dataset.csv" in dp)
    chk("code: python + link to the script", "python" in cd.lower() and "09_gradient_boosting_xgboost.py" in cd)
    chk("results: confusion matrix and accuracy", "confusion" in plain(rs) and "accuracy" in plain(rs))
    chk("conclusions section has 3+ paragraphs", len(re.findall(r"<p>", cn)) >= 3)
    if name == "GradientBoosting":
        ovt = plain(ov)
        chk("overview: running sum, negative gradient, residuals, learning rate, overfit", all(k in ovt for k in ["running sum", "negative gradient", "residual", "learning rate", "overfit"]))
        chk("overview: squared-error loss explained", "squared-error" in ovt)
        chk("classifier named (GradientBoostingClassifier)", "GradientBoostingClassifier" in cd)
        chk("results: two or more settings tuned", "learning rate" in plain(rs) and "depth" in plain(rs) and "trees" in plain(rs))
        chk("results: validation error as trees are added (figure)", "gb_05_validation_curves" in rs)
        chk("results: compared with AdaBoost", "adaboost" in plain(rs) and "gb_07_confusion_matrices" in rs)
    else:
        ovt = plain(ov)
        chk("overview: regularized objective, leaves, leaf weights, early stopping", all(k in ovt for k in ["regularized objective", "number of leaves", "leaf weights", "early stopping"]))
        chk("data prep: categorical columns to numbers, step shown", "xgb_02_onehot_step" in dp and "needs numbers" in plain(dp))
        chk("code: xgboost package, validation set for early stopping", "xgboost" in cd.lower() and "early_stopping_rounds" in cd and "validation set" in plain(dp))
        chk("results: tuning at least two settings and validation accuracy change", "xgb_05_validation_curves" in rs and "learning rate" in plain(rs) and "depth" in plain(rs))
        chk("results: feature importance plot", "xgb_08_importance" in rs)
        chk("results: one table comparing all six methods", all(m in rs for m in ["Naive Bayes", "Decision tree", "Logistic regression", "AdaBoost", "Gradient boosting", "XGBoost"]) and "xgb_09_all_models" in rs)
        chk("results: which did best, and by how much", "which did best, and by how much" in plain(rs))

print("== Conclusions tab")
C = main(read("conclusions.html"))
cp = paras(C)
chk(f"at least 5 paragraphs ({len(cp)})", len(cp) >= 5)
chk(f"images ({C.count('<img')})", C.count("<img") >= 2)
chk("no placeholder text", "coming in" not in plain(C))
low = plain(C)
bad = [w for w in ["model", "method", "algorithm", "regression", "boost", "classif", "dataset", "accuracy", "validation", "overfit", "feature", "gradient", "python", "scikit", "confusion matrix"] if re.search(r"\b" + re.escape(w), low)]
chk(f"no model names or technical jargon {bad}", not bad)
sent = re.compile(r"[.!?](?:\s|$)")
chk("each paragraph is about ten sentences (8 to 12): " + str([len(sent.findall(plain(p))) for p in cp]), all(8 <= len(sent.findall(plain(p))) <= 12 for p in cp))

print("== Whole site")
pages = ["index", "introduction", "dataprep_eda", "clustering", "pca", "naivebayes", "dectrees", "regression", "adaboost", "gradientboosting", "xgboost", "conclusions"]
pat = re.compile(r"(?<![A-Za-z])(I|me|my|mine|we|We|our|Our|ours|myself)(?![A-Za-z'])")
fp = {}
for f in pages:
    b = html.unescape(re.sub(r"<script.*?</script>|<sub>.*?</sub>|<sup>.*?</sup>|<[^>]+>", " ", main(read(f + ".html"))))
    h = [m.group(0) for m in pat.finditer(b)]
    if h:
        fp[f] = h[:3]
chk(f"no first-person words outside About Me {fp}", not fp)
miss = []
for f in pages + ["about"]:
    for u in re.findall(r'(?:src|href)="([^"#]+)"', read(f + ".html")):
        if not u.startswith(("http", "mailto")) and not os.path.exists(u):
            miss.append((f, u))
chk(f"every local image and link exists ({len(miss)} missing) {miss[:3]}", not miss)
placeholders = [f for f in pages if "to be completed" in plain(read(f + ".html")) or "coming in" in plain(main(read(f + ".html")))]
chk(f"no placeholder pages left {placeholders}", not placeholders)
nav = read("index.html")
chk("tabs: Regression, AdaBoost, GradientBoosting, XGBoost, Conclusions present", all(x in nav for x in ["Regression", "AdaBoost", "GradientBoosting", "XGBoost", "Conclusions"]))
print("\nFAILED:", len(FAILS))
for f in FAILS:
    print(" -", f)
