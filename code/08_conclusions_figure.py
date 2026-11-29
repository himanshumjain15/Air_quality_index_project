"""Plain-language charts and numbers for the Conclusions tab.

Chart 1: how often a city-day was Unhealthy (US AQI 101 or more) by season, and on hot, very sunny days by wind.
Chart 2: how well a warning built from the weather alone works, for a careful and for a cautious setting.
Input : data/clean/daily_city_air_weather_clean.csv, gb_xgb_results.json, reg_ada_results.json
Output: images/concl_risky_days.png, images/concl_warning_tradeoff.png, data/clean/conclusions_numbers.json

Run:  python code/08_conclusions_figure.py      (after 07 and 09)
"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns

ROOT = Path(__file__).resolve().parents[1]
CLEAN, IMG = ROOT / "data" / "clean", ROOT / "images"
sns.set_theme(style="whitegrid", context="talk", font_scale=0.7)
BLUE, ORANGE, RED, GREEN, GREY = "#2a6fdb", "#f28e2b", "#d1495b", "#2e9e5b", "#6b7280"

d = pd.read_csv(CLEAN / "daily_city_air_weather_clean.csv", parse_dates=["date"])
d["unhealthy"] = d["aqi_max"] >= 101
HOT, SUNNY = 30.0, 24.0                      # maximum temperature (C) and solar radiation (MJ/m2 per day)
q1, q2 = d["wind_max"].quantile([1 / 3, 2 / 3])
hot_sunny = (d["temp_max"] >= HOT) & (d["solar_rad"] >= SUNNY)
calm, windy = d["wind_max"] <= q1, d["wind_max"] >= q2
breezy = ~calm & ~windy

N = {
    "days": int(len(d)), "unhealthy_days": int(d["unhealthy"].sum()), "unhealthy_share": float(d["unhealthy"].mean()),
    "season_share": d.groupby("season")["unhealthy"].mean().round(4).to_dict(),
    "hot_sunny_unhealthy": float(d.loc[hot_sunny, "unhealthy"].mean()), "other_unhealthy": float(d.loc[~hot_sunny, "unhealthy"].mean()),
    "hot_sunny_calm": float(d.loc[hot_sunny & calm, "unhealthy"].mean()), "hot_sunny_breezy": float(d.loc[hot_sunny & breezy, "unhealthy"].mean()),
    "hot_sunny_windy": float(d.loc[hot_sunny & windy, "unhealthy"].mean()),
    "wind_cut_calm_kmh": float(q1), "wind_cut_windy_kmh": float(q2), "thresholds": {"hot_max_temp_c": HOT, "sunny_solar_mj": SUNNY},
}

fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.8), gridspec_kw={"width_ratios": [1, 1.25]})
order = ["Winter", "Spring", "Summer", "Fall"]
vals = [N["season_share"][s] * 100 for s in order]
bars = axes[0].bar(order, vals, color=[BLUE, GREEN, RED, ORANGE])
for b, v in zip(bars, vals):
    axes[0].text(b.get_x() + b.get_width() / 2, v + 0.8, f"{v:.0f}%", ha="center", fontsize=11, fontweight="bold")
axes[0].set_ylim(0, 33)
axes[0].set_ylabel("Share of days with unhealthy air (%)")
axes[0].set_title("Summer is the danger season", fontsize=11)
axes[0].grid(axis="x", visible=False)
labels = ["All other days", "Hot and sunny,\nwindy", "Hot and sunny,\nbreezy", "Hot and sunny,\ncalm"]
vals = [N["other_unhealthy"] * 100, N["hot_sunny_windy"] * 100, N["hot_sunny_breezy"] * 100, N["hot_sunny_calm"] * 100]
bars = axes[1].bar(labels, vals, color=[GREY, "#f4a6b0", "#e3707f", RED])
for b, v in zip(bars, vals):
    axes[1].text(b.get_x() + b.get_width() / 2, v + 1, f"{v:.0f}%", ha="center", fontsize=11, fontweight="bold")
axes[1].set_ylim(0, 65)
axes[1].set_title("Hot, sunny and still days are the riskiest", fontsize=11)
axes[1].grid(axis="x", visible=False)
axes[1].tick_params(axis="x", labelsize=9)
fig.suptitle(f"How often the air was unhealthy ({N['days']:,} city-days in 55 US cities, 2023)", fontsize=12, y=1.02)
fig.tight_layout()
fig.savefig(IMG / "concl_risky_days.png", dpi=130, bbox_inches="tight")
plt.close(fig)

# warning trade-off: one yes/no warning (unhealthy day or not) from the weather alone, set to raise few, balanced or many alerts
GX = json.loads((CLEAN / "gb_xgb_results.json").read_text(encoding="utf-8"))
RA = json.loads((CLEAN / "reg_ada_results.json").read_text(encoding="utf-8"))
pick = lambda prefix: [v for k, v in RA["logistic"].items() if k.startswith(prefix)][0]
settings = [("Few alerts", pick("Logistic, default")), ("Balanced", pick("Logistic, cut-off")), ("Many alerts", pick("Logistic, balanced"))]
best = GX["models"][GX["ranking_by_accuracy"][0]]
N["warning"] = {name: {"caught": v["recall"], "right": v["precision"]} for name, v in settings}
N["best_three_group"] = {"accuracy": best["accuracy"], "baseline_accuracy": GX["baseline_accuracy"], "caught": best["recall"]["Unhealthy"], "right": best["precision"]["Unhealthy"]}
fig, ax = plt.subplots(figsize=(9.2, 4.9))
x = range(len(settings))
b1 = ax.bar([i - 0.19 for i in x], [v["recall"] * 100 for _, v in settings], 0.38, color=RED, label="Unhealthy days that were caught")
b2 = ax.bar([i + 0.19 for i in x], [v["precision"] * 100 for _, v in settings], 0.38, color=BLUE, label="Alerts that turned out to be right")
for b in list(b1) + list(b2):
    ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 1.2, f"{b.get_height():.0f}%", ha="center", fontsize=11, fontweight="bold")
ax.set_xticks(list(x))
ax.set_xticklabels([n for n, _ in settings])
ax.set_ylim(0, 100)
ax.set_ylabel("Percent")
ax.grid(axis="x", visible=False)
ax.legend(loc="upper left", fontsize=9)
ax.set_title("A warning built from the weather alone: the more unhealthy days it catches, the more false alarms it raises", fontsize=10)
fig.tight_layout()
fig.savefig(IMG / "concl_warning_tradeoff.png", dpi=130, bbox_inches="tight")
plt.close(fig)
(CLEAN / "conclusions_numbers.json").write_text(json.dumps(N, indent=2), encoding="utf-8")
print(json.dumps({"warning": N["warning"], "best_three_group": N["best_three_group"]}, indent=1))
