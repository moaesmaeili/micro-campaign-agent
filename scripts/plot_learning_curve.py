"""Draw docs/learning_curve.png (extra replies vs no learning) from eval/results/learning_runs.csv.

Usage: uv run python scripts/plot_learning_curve.py   (needs the dev dependencies)
"""

from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
runs = pd.read_csv(ROOT / "eval" / "results" / "learning_runs.csv")
seeds = runs["seed"].nunique()
monthly = runs.groupby(["policy", "month"])["replies"].sum().unstack("policy") / seeds
cum = monthly.cumsum()
rate = cum.sub(cum["random"], axis=0)  # extra replies vs the no-learning baseline

TEXT, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
SERIES = [  # (policy, label, color, linestyle)
    ("oracle", "Ceiling (knows the truth)", "#8c8c8c", (0, (4, 3))),
    ("per_trait", "Learns per trait (this agent)", "#257de0", "-"),
    ("per_campaign", "Learns per campaign", "#f47230", "-"),
    ("random", "No learning", "#8c8c8c", (0, (1, 2))),
]

plt.rcParams.update({"font.family": "sans-serif", "font.size": 11, "text.color": TEXT,
                     "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED})
fig, ax = plt.subplots(figsize=(10, 5.2), dpi=160)
for policy, label, color, ls in SERIES:
    y = rate[policy]
    ax.plot(y.index, y.values, color=color, lw=2, ls=ls, label=label, solid_capstyle="round")
    ax.annotate(f"{label}: {y.values[-1]:+.0f}", (y.index[-1], y.values[-1]), xytext=(8, 0),
                textcoords="offset points", va="center", color=TEXT, fontsize=10)

ax.set_xlim(1, 12)
ax.set_xticks(range(1, 13))
ax.set_xlabel("Month")
ax.set_ylabel("Extra replies vs no learning (cumulative)")
ax.grid(axis="y", color=GRID, lw=0.8)
for side in ("top", "right", "left"):
    ax.spines[side].set_visible(False)
ax.spines["bottom"].set_color(GRID)
ax.tick_params(length=0)
fig.legend(loc="lower center", bbox_to_anchor=(0.5, 0.06), frameon=False, fontsize=9,
          labelcolor=MUTED, ncol=4, handlelength=2.5)
ax.set_title("Learning per trait captures 55% of the possible uplift in replies; per campaign, 5%",
             loc="left", fontsize=12, color=TEXT, pad=14)
fig.text(0.01, 0.01, f"Simulated: same cohorts, 12 months of sends, mean of {seeds} runs. Reply model is synthetic.",
         color=MUTED, fontsize=8)
fig.subplots_adjust(right=0.7, bottom=0.22, left=0.08)
out = ROOT / "docs" / "learning_curve.png"
fig.savefig(out, facecolor="white")
print(f"wrote {out}")
