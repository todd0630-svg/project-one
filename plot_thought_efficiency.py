import argparse
import csv
from pathlib import Path
from typing import Dict, List

import matplotlib.pyplot as plt


MODEL_PALETTE = [
    "#0284c7",
    "#0d9488",
    "#d97706",
    "#4f46e5",
    "#dc2626",
    "#65a30d",
]


def load_summary_rows(csv_path: Path) -> List[Dict[str, object]]:
    rows: List[Dict[str, object]] = []
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        for raw in csv.DictReader(handle):
            rows.append({
                "model": raw["model"].strip(),
                "faction": raw["faction"].strip(),
                "games": int(raw["games"]),
                "mean_oas": float(raw["mean_oas"]),
                "thought_share_pct": float(raw["thought_share_pct"]),
                "retries": int(raw["retries"]),
                "oas_per_1k_tokens": float(raw["oas_per_1k_tokens"]),
            })
    return rows


def plot_thought_vs_efficiency(
    csv_path: Path = Path("artifacts/league/token_oas_summary.csv"),
    out_path: Path = Path("artifacts/league/thought_vs_oas_per_1k.png"),
    mode: str = "faction",
    show: bool = False,
) -> None:
    all_rows = load_summary_rows(csv_path)
    if mode == "model":
        rows = [row for row in all_rows if row["faction"] == ""]
    elif mode == "all":
        rows = all_rows
    else:
        rows = [row for row in all_rows if row["faction"] != ""]

    if not rows:
        raise ValueError(f"No rows matched mode='{mode}' in {csv_path}")

    models = sorted({str(row["model"]) for row in all_rows})
    color_map = {
        model: MODEL_PALETTE[index % len(MODEL_PALETTE)]
        for index, model in enumerate(models)
    }

    fig, ax = plt.subplots(figsize=(9.5, 6.2), dpi=150)
    max_games = max(int(row["games"]) for row in rows)

    def scale_fn(games: int) -> float:
        return 60.0 + (games / max(1, max_games)) * 340.0

    for model in models:
        model_rows = [row for row in rows if row["model"] == model]
        if not model_rows:
            continue

        faction_rows = [row for row in model_rows if row["faction"] != ""]
        rollup_rows = [row for row in model_rows if row["faction"] == ""]

        if faction_rows:
            ax.scatter(
                [row["thought_share_pct"] for row in faction_rows],
                [row["oas_per_1k_tokens"] for row in faction_rows],
                s=[scale_fn(int(row["games"])) for row in faction_rows],
                c=color_map[model],
                alpha=0.82,
                edgecolors="#0f172a",
                linewidths=0.9,
                label=model,
                zorder=3,
            )
            for row in faction_rows:
                short_faction = str(row["faction"])[:4]
                ax.annotate(
                    f"{short_faction} (r={row['retries']})",
                    xy=(
                        float(row["thought_share_pct"]),
                        float(row["oas_per_1k_tokens"]),
                    ),
                    xytext=(6, 5),
                    textcoords="offset points",
                    fontsize=7.5,
                    color="#1e293b",
                )

        if rollup_rows:
            ax.scatter(
                [row["thought_share_pct"] for row in rollup_rows],
                [row["oas_per_1k_tokens"] for row in rollup_rows],
                s=[scale_fn(int(row["games"])) for row in rollup_rows],
                facecolors="none",
                edgecolors=color_map[model],
                linewidths=2.2,
                marker="D",
                label=None if faction_rows else model,
                zorder=4,
            )

    size_samples = sorted({
        max(1, min(int(row["games"]), games))
        for row in rows
        for games in (4, 8, 16)
    })
    size_handles = [
        ax.scatter(
            [],
            [],
            s=scale_fn(games),
            c="#cbd5e1",
            edgecolors="#0f172a",
            linewidths=0.8,
            label=f"{games} games",
        )
        for games in size_samples
    ]

    model_legend = ax.legend(loc="upper right", title="Model", frameon=True)
    ax.add_artist(model_legend)
    if mode == "all":
        size_handles.append(
            ax.scatter(
                [],
                [],
                s=140,
                facecolors="none",
                edgecolors="#0f172a",
                linewidths=2.0,
                marker="D",
                label="Model rollup",
            )
        )
    ax.legend(
        handles=size_handles,
        loc="lower right",
        title="Sample Size",
        frameon=True,
    )

    ax.set_title(
        "SIGNAL / NOISE: Thought-Token Share vs. OAS per 1k Tokens"
    )
    ax.set_xlabel("Thought-Token Share (%)")
    ax.set_ylabel("OAS per 1k Tokens (higher is more efficient)")
    ax.grid(True, linestyle=":", alpha=0.6)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(out_path)
    print(f"Saved scatter plot to {out_path}")
    if show:
        plt.show()
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--csv",
        type=Path,
        default=Path("artifacts/league/token_oas_summary.csv"),
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("artifacts/league/thought_vs_oas_per_1k.png"),
    )
    parser.add_argument(
        "--mode",
        choices=["faction", "model", "all"],
        default="faction",
    )
    args = parser.parse_args()
    plot_thought_vs_efficiency(args.csv, args.out, args.mode)
