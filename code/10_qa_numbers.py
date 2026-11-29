"""Numbers and one chart for the Q&A section of the Introduction (answers to the ten questions).

Input : data/clean/daily_city_air_weather_clean.csv, city_air_weather_health_clean.csv, county_health_clean.csv,
        clustering_results.json
Output: data/clean/qa_numbers.json, images/qa_smoke_two_bursts.png

Run:  python code/10_qa_numbers.py
"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

ROOT = Path(__file__).resolve().parents[1]
CLEAN, IMG = ROOT / "data" / "clean", ROOT / "images"
sns.set_theme(style="whitegrid", context="talk", font_scale=0.7)
BLUE, ORANGE, RED, GREEN, GREY = "#2a6fdb", "#f28e2b", "#d1495b", "#2e9e5b", "#6b7280"

d = pd.read_csv(CLEAN / "daily_city_air_weather_clean.csv", parse_dates=["date"])
city = pd.read_csv(CLEAN / "city_air_weather_health_clean.csv")
cty = pd.read_csv(CLEAN / "county_health_clean.csv")
CR = json.loads((CLEAN / "clustering_results.json").read_text(encoding="utf-8"))
d["unhealthy"] = d["aqi_max"] >= 101
N = {"days": int(len(d)), "cities": int(d["city"].nunique()), "above_who_share": float((d["pm2_5"] > 15).mean())}

# Q1: which cities had the most unhealthy days, and what sets them apart
s = d.groupby("city").agg(share=("unhealthy", "mean"), days=("unhealthy", "sum"), tmax=("temp_max", "mean"), sun=("solar_rad", "mean"),
                          wind=("wind_max", "mean"), pm=("pm2_5", "mean")).sort_values("share", ascending=False)
N["q1"] = {"top": [{"city": i, "share": float(r.share), "days": int(r.days)} for i, r in s.head(6).iterrows()],
           "bottom": [{"city": i, "share": float(r.share), "days": int(r.days)} for i, r in s.tail(6).iterrows()],
           "top8_mean_high_temp_c": float(s.head(8)["tmax"].mean()), "bottom8_mean_high_temp_c": float(s.tail(8)["tmax"].mean()),
           "top8_mean_sun": float(s.head(8)["sun"].mean()), "bottom8_mean_sun": float(s.tail(8)["sun"].mean()),
           "cities_with_no_unhealthy_day": int((s["days"] == 0).sum()), "cities_with_no_unhealthy_day_names": s[s["days"] == 0].index.tolist()}

# Q2: ozone, sunshine and temperature
d["sun_q"] = pd.qcut(d["solar_rad"], 5, labels=False)
d["t_q"] = pd.qcut(d["temp_mean"], 5, labels=False)
N["q2"] = {"ozone_by_sun_quintile": [float(x) for x in d.groupby("sun_q")["ozone_max"].mean()],
           "ozone_by_temp_quintile": [float(x) for x in d.groupby("t_q")["ozone_max"].mean()],
           "sun_cuts": [float(x) for x in d["solar_rad"].quantile([.2, .4, .6, .8])], "temp_cuts": [float(x) for x in d["temp_mean"].quantile([.2, .4, .6, .8])]}

# Q3: rain
g = d.groupby(d["precip_mm"] >= 1)["pm2_5"]
N["q3"] = {"dry_median": float(g.median()[False]), "rain_median": float(g.median()[True]), "dry_mean": float(g.mean()[False]), "rain_mean": float(g.mean()[True]),
           "dry_days": int(g.count()[False]), "rain_days": int(g.count()[True])}

# Q4: wind
d["wind3"] = pd.qcut(d["wind_max"], 3, labels=["calm", "breezy", "windy"])
w = d.groupby("wind3", observed=True)["pm2_5"].mean()
N["q4"] = {"calm_mean": float(w["calm"]), "breezy_mean": float(w["breezy"]), "windy_mean": float(w["windy"]),
           "calm_cut_kmh": float(d["wind_max"].quantile(1 / 3)), "windy_cut_kmh": float(d["wind_max"].quantile(2 / 3))}

# Q5: the June 2023 smoke
base = d[(d["date"] < "2023-05-15") | (d["date"] > "2023-08-31")].groupby("city")["pm2_5"].median()
b1 = d[d["date"].between("2023-06-05", "2023-06-09")].groupby("city")["pm2_5"].max()
b2 = d[d["date"].between("2023-06-27", "2023-06-30")].groupby("city")["pm2_5"].max()
h1, h2 = set(b1[b1 > 30].index), set(b2[b2 > 30].index)
hit = sorted(h1 | h2)


def longest_run(x):
    best = cur = 0
    for v in x:
        cur = cur + 1 if v else 0
        best = max(best, cur)
    return best


rows = []
for c in hit:
    x = d[(d["city"] == c) & d["date"].between("2023-06-01", "2023-07-15")].sort_values("date")
    over = (x["pm2_5"] > 2 * base[c]).to_numpy()
    rows.append({"city": c, "days_over_double_usual": int(over.sum()), "longest_run": int(longest_run(over))})
r = pd.DataFrame(rows)
peak = d[d["date"].between("2023-05-15", "2023-07-31")].sort_values("pm2_5", ascending=False).groupby("city").head(1).sort_values("pm2_5", ascending=False)
N["q5"] = {"burst1_cities": len(h1), "burst2_cities": len(h2), "either": len(hit), "both": len(h1 & h2), "never_reached": int(d["city"].nunique() - len(hit)),
           "median_days_over_double_usual": float(r["days_over_double_usual"].median()), "median_longest_run_days": float(r["longest_run"].median()),
           "longest_run_max": int(r["longest_run"].max()), "longest_run_city": r.loc[r["longest_run"].idxmax(), "city"],
           "ny_peak": float(d[d["city"] == "New York"]["pm2_5"].max()), "ny_peak_date": str(d.loc[d[d["city"] == "New York"]["pm2_5"].idxmax(), "date"].date()),
           "highest": [{"city": row["city"], "pm2_5": float(row["pm2_5"]), "date": str(row["date"].date())} for _, row in peak.head(4).iterrows()],
           "who_guideline": 15, "hit_cities": hit,
           "region_of_hit": "Northeast, Mid-Atlantic, Midwest and Ohio Valley"}

fig, ax = plt.subplots(figsize=(11.5, 5.0))
for c, col in [("New York", RED), ("Chicago", BLUE), ("Pittsburgh", ORANGE), ("Phoenix", GREEN)]:
    x = d[(d["city"] == c) & d["date"].between("2023-05-28", "2023-07-15")]
    ax.plot(x["date"], x["pm2_5"], color=col, lw=2, label=c)
for a, b in [("2023-06-05", "2023-06-09"), ("2023-06-27", "2023-06-30")]:
    ax.axvspan(pd.Timestamp(a), pd.Timestamp(b), color="#f4d6da", alpha=0.6)
ax.axhline(15, color="k", ls=":", lw=1)
ax.text(pd.Timestamp("2023-07-15"), 12.6, "World Health Organization daily guideline (15)", fontsize=8.5, ha="right",
        bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="none", alpha=0.85))
ax.axhline(30, color=GREY, ls=":", lw=1)
ax.text(pd.Timestamp("2023-07-15"), 31.6, "twice the guideline (30)", fontsize=8.5, color=GREY, ha="right",
        bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="none", alpha=0.85))
ax.text(pd.Timestamp("2023-06-05"), 86, "first burst", fontsize=9, color=RED)
ax.text(pd.Timestamp("2023-06-25"), 86, "second burst", fontsize=9, color=RED)
ax.set_ylim(0, 90)
ax.set_ylabel("Daily average of fine particles (ug/m3)")
ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))
ax.legend(loc="upper right", ncol=2, fontsize=9, bbox_to_anchor=(1.0, 0.93))
ax.set_title("Smoke arrived in two bursts: Phoenix, far from the smoke, stayed clean", fontsize=11)
fig.tight_layout()
fig.savefig(IMG / "qa_smoke_two_bursts.png", dpi=130, bbox_inches="tight")
plt.close(fig)

# Q6: asthma and fine particles across the 50 cities
city["pm3"] = pd.qcut(city["pm2_5_mean"], 3, labels=["low", "mid", "high"])
N["q6"] = {"r": float(city["pm2_5_mean"].corr(city["asthma"])), "asthma_by_pm_third": {k: float(v) for k, v in city.groupby("pm3", observed=True)["asthma"].mean().items()},
           "cities": int(len(city)), "highest_asthma": city.loc[city["asthma"].idxmax(), ["city", "asthma"]].tolist(),
           "lowest_asthma": city.loc[city["asthma"].idxmin(), ["city", "asthma"]].tolist(),
           "la_asthma": float(city.loc[city["city"] == "Los Angeles", "asthma"].iloc[0]), "city_median_asthma": float(city["asthma"].median())}

# Q7: smoking and COPD across counties
cty["q"] = pd.qcut(cty["smoking"], 5, labels=False)
q = cty.groupby("q").agg(smoke=("smoking", "mean"), copd=("copd", "mean"))
N["q7"] = {"r": float(cty["smoking"].corr(cty["copd"])), "counties": int(len(cty)), "lowest_fifth_smoking": float(q.loc[0, "smoke"]), "lowest_fifth_copd": float(q.loc[0, "copd"]),
           "highest_fifth_smoking": float(q.loc[4, "smoke"]), "highest_fifth_copd": float(q.loc[4, "copd"])}

# Q8: regions
rg = city.groupby("region")[["pm2_5_mean", "asthma", "copd", "smoking"]].mean()
N["q8"] = {k: {a: float(b) for a, b in v.items()} for k, v in rg.to_dict("index").items()}
N["q8_counts"] = {k: int(v) for k, v in city["region"].value_counts().items()}

# Q9: city types from Part 2
N["q9"] = {"sizes": {k: len(v) for k, v in CR["main_cluster_members"].items()}, "members": CR["main_cluster_members"]}

# Q10: warning signs
q1_, q2_ = d["wind_max"].quantile([1 / 3, 2 / 3])
hs = (d["temp_max"] >= 30) & (d["solar_rad"] >= 24)
N["q10"] = {"summer_share": float(d[d["season"] == "Summer"]["unhealthy"].mean()), "fall_share": float(d[d["season"] == "Fall"]["unhealthy"].mean()),
            "hot_sunny_share": float(d[hs]["unhealthy"].mean()), "other_share": float(d[~hs]["unhealthy"].mean()),
            "hot_sunny_calm_share": float(d[hs & (d["wind_max"] <= q1_)]["unhealthy"].mean()), "hot_sunny_windy_share": float(d[hs & (d["wind_max"] >= q2_)]["unhealthy"].mean()),
            "calm_cut_kmh": float(q1_), "windy_cut_kmh": float(q2_), "hot_sunny_days": int(hs.sum()), "unhealthy_share": float(d["unhealthy"].mean()),
            "summer_share_of_unhealthy": float(d.loc[d["unhealthy"], "season"].eq("Summer").mean())}

(CLEAN / "qa_numbers.json").write_text(json.dumps(N, indent=2), encoding="utf-8")
print(json.dumps({k: N[k] for k in ["q3", "q4", "q5", "q7", "q10"]}, indent=1))
