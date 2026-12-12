"""Optional presentation figure from analyze.py CSVs (Matplotlib; offline after setup)."""
import argparse
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


def changed_limit_figure(tables):
    with (tables / "recovery-work.csv").open(encoding="utf-8") as stream:
        rows = {(r["variant"], int(r["seed"])): r for r in csv.DictReader(stream)
                if r["case"] == "PB15" and r["variant"] in {"C", "D"}}
    seeds = [7, 19, 43]
    if set(rows) != {(variant, seed) for variant in ("C", "D") for seed in seeds}:
        raise ValueError("Expected the original and two repeat pairs on PB15")
    fig, axes = plt.subplots(1, 2, figsize=(10.6, 4.35), layout="constrained")
    for ax, field, scale, title in zip(axes, ["resume_prompt", "resume_to_return_ms"], [1, 1000],
                                      ["Prompt tokens during recovery", "Resumed worker time (seconds)"]):
        for variant, offset, color in [("C", -.19, "#235588"), ("D", .19, "#14735e")]:
            values = [float(rows[variant, seed][field]) / scale for seed in seeds]
            bars = ax.bar([i + offset for i in range(3)], values, width=.36, label=variant, color=color)
            ax.bar_label(bars, labels=[f"{x:.0f}" if scale == 1 else f"{x:.2f}" for x in values],
                         fontsize=8, padding=3)
        ax.set_xticks(range(3), [f"Seed {s}" for s in seeds])
        ax.set_title(title, fontsize=12)
        ax.set_ylim(bottom=0, top=ax.get_ylim()[1] * 1.12)
        ax.spines[["top", "right"]].set_visible(False)
    fig.suptitle("Changed archive limit · paired real-model recovery", fontsize=15)
    axes[0].legend(loc="upper left", ncols=2, frameon=False)
    return fig


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tables", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--recovery", action="store_true", help="Plot the three prespecified PB15 C/D seed pairs")
    args = parser.parse_args()
    if args.recovery:
        fig = changed_limit_figure(args.tables)
        with args.out.open("xb") as out:
            fig.savefig(out, format="png", dpi=180, metadata={"Software": "PocketAgent evaluation"})
        plt.close(fig)
        return
    with (args.tables / "cohorts.csv").open(encoding="utf-8") as stream:
        data = sorted((r for r in csv.DictReader(stream) if r["cohort"] == "main"), key=lambda r: r["variant"])
    if len(data) != 4:
        raise ValueError("Expected all four original main variants")
    fig, axes = plt.subplots(1, 2, figsize=(9.4, 4.25), layout="constrained")
    for ax, numerator, denominator, heading in zip(axes, ["completion_pass", "recovery_pass"],
            ["completion_eligible", "recovery_eligible"], ["Required a completed report", "Required recovery after interruption"]):
        labels = [r["variant"] for r in data]
        frac = [int(r[numerator])/int(r[denominator]) for r in data]
        bars = ax.barh(labels, frac, color=["#566677", "#566677", "#235588", "#14735e"], height=.64)
        ax.invert_yaxis()
        ax.set(xlim=(0, 1.13), xlabel="Fraction meeting the case rubric", title=heading)
        ax.set_xticks([0,.25,.5,.75,1], ["0", ".25", ".50", ".75", "1"])
        ax.bar_label(bars, labels=[r[numerator]+"/"+r[denominator] for r in data], padding=5)
        ax.spines[["right","top"]].set_visible(False)
    fig.suptitle("PocketBench · original frozen cohort, seed 7", fontsize=15)
    with args.out.open("xb") as out:
        fig.savefig(out, format="png", dpi=180, metadata={"Software":"PocketAgent evaluation"})
    plt.close(fig)


if __name__ == "__main__":
    main()
