import csv
import math
from pathlib import Path
from typing import Dict, List, Optional

import matplotlib.pyplot as plt


FACTIONS = ["Cartographer", "Broker", "Saboteur", "Architect"]
FACTION_COLORS = {
    "Cartographer": "#0284c7",
    "Broker": "#0d9488",
    "Saboteur": "#d97706",
    "Architect": "#4f46e5",
}


def _load_rows(csv_path: Path) -> List[Dict]:
    rows: List[Dict] = []
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            rows.append({
                "label": row["config_label"],
                "n_games": int(row.get("n_games", 100)),
                "spread": float(row["win_rate_spread_pts"]),
                "price_std": float(row["price_std_cr"]),
                "audits": float(row["audits_per_game"]),
                "catch_rate": float(row["bluff_catch_rate_pct"]),
                "is_pareto": row["is_pareto"].strip().lower() == "true",
                "win_rates": {
                    "Cartographer": float(row["win_rate_cartographer_pct"]),
                    "Broker": float(row["win_rate_broker_pct"]),
                    "Saboteur": float(row["win_rate_saboteur_pct"]),
                    "Architect": float(row["win_rate_architect_pct"]),
                },
            })
    return rows


def _split_rows(rows: List[Dict]):
    pareto = [row for row in rows if row["is_pareto"]]
    dominated = [row for row in rows if not row["is_pareto"]]
    pareto_sorted = sorted(pareto, key=lambda row: (row["spread"], row["price_std"]))
    return pareto_sorted, dominated


def plot_pareto_frontier(
    csv_path: Path = Path("artifacts/signal_noise_sweep.csv"),
    out_path: Path = Path("artifacts/pareto_frontier.png"),
    show: bool = False,
) -> None:
    rows = _load_rows(csv_path)
    pareto_sorted, dominated = _split_rows(rows)
    fig, ax = plt.subplots(figsize=(9, 6), dpi=150)

    if dominated:
        ax.scatter(
            [row["spread"] for row in dominated],
            [row["price_std"] for row in dominated],
            c="#94a3b8",
            s=70,
            alpha=0.75,
            label="Dominated",
            zorder=2,
        )

    if pareto_sorted:
        ax.plot(
            [row["spread"] for row in pareto_sorted],
            [row["price_std"] for row in pareto_sorted],
            color="#0ea5e9",
            linestyle="--",
            linewidth=1.5,
            alpha=0.8,
            zorder=3,
        )
        ax.scatter(
            [row["spread"] for row in pareto_sorted],
            [row["price_std"] for row in pareto_sorted],
            c="#0284c7",
            s=110,
            edgecolors="#0f172a",
            linewidths=1.0,
            label="Pareto-optimal",
            zorder=4,
        )
        for row in pareto_sorted:
            ax.annotate(
                f"{row['label']}\n(aud={row['audits']:.1f})",
                xy=(row["spread"], row["price_std"]),
                xytext=(8, 6),
                textcoords="offset points",
                fontsize=7.5,
                color="#0f172a",
            )

    ax.set_title("SIGNAL / NOISE Balance Sweep: Win-Rate Spread vs. Price Volatility")
    ax.set_xlabel("Win-Rate Spread (max - min faction %, lower is better)")
    ax.set_ylabel("Market Price Std Dev (CR, lower is better)")
    ax.grid(True, linestyle=":", alpha=0.6)
    ax.legend(loc="upper right")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(out_path)
    print(f"Saved plot to {out_path}")
    if show:
        plt.show()
    plt.close(fig)


def plot_pareto_and_winrates(
    csv_path: Path = Path("artifacts/signal_noise_sweep.csv"),
    out_path: Path = Path("artifacts/pareto_and_winrates.png"),
    show: bool = False,
) -> None:
    rows = _load_rows(csv_path)
    pareto_sorted, dominated = _split_rows(rows)
    fig, (ax_left, ax_right) = plt.subplots(1, 2, figsize=(15, 6.2), dpi=150)

    if dominated:
        ax_left.scatter(
            [row["spread"] for row in dominated],
            [row["price_std"] for row in dominated],
            c="#94a3b8",
            s=70,
            alpha=0.75,
            label="Dominated",
            zorder=2,
        )
    if pareto_sorted:
        ax_left.plot(
            [row["spread"] for row in pareto_sorted],
            [row["price_std"] for row in pareto_sorted],
            color="#0ea5e9",
            linestyle="--",
            linewidth=1.5,
            alpha=0.85,
            zorder=3,
        )
        ax_left.scatter(
            [row["spread"] for row in pareto_sorted],
            [row["price_std"] for row in pareto_sorted],
            c="#0284c7",
            s=115,
            edgecolors="#0f172a",
            linewidths=1.0,
            label="Pareto-optimal",
            zorder=4,
        )
        for index, row in enumerate(pareto_sorted, start=1):
            ax_left.annotate(
                f"P{index}: {row['label']}\n(aud={row['audits']:.1f})",
                xy=(row["spread"], row["price_std"]),
                xytext=(8, 6),
                textcoords="offset points",
                fontsize=7.5,
                color="#0f172a",
            )

    ax_left.set_title("Pareto Frontier (Spread vs. Price Volatility)")
    ax_left.set_xlabel("Win-Rate Spread (max - min faction %, lower is better)")
    ax_left.set_ylabel("Market Price Std Dev (CR, lower is better)")
    ax_left.grid(True, linestyle=":", alpha=0.6)
    ax_left.legend(loc="upper right")

    if pareto_sorted:
        labels = [f"P{i}: {row['label']}" for i, row in enumerate(pareto_sorted, start=1)]
        bottoms = [0.0] * len(pareto_sorted)
        for faction in FACTIONS:
            values = [row["win_rates"][faction] for row in pareto_sorted]
            ax_right.bar(
                labels,
                values,
                bottom=bottoms,
                width=0.62,
                color=FACTION_COLORS[faction],
                edgecolor="#ffffff",
                linewidth=0.8,
                label=faction,
            )
            bottoms = [bottom + value for bottom, value in zip(bottoms, values)]
        ax_right.axhline(25.0, color="#334155", linestyle=":", linewidth=1.2, label="Equal share (25%)")
        ax_right.set_ylim(0, max(105.0, max(bottoms) * 1.05))
        ax_right.tick_params(axis="x", rotation=25, labelsize=8.5)
        for tick in ax_right.get_xticklabels():
            tick.set_ha("right")
    else:
        ax_right.text(0.5, 0.5, "No Pareto-optimal rows found", ha="center", va="center")

    ax_right.set_title("Faction Win-Rate Share (Pareto-Optimal Configs)")
    ax_right.set_ylabel("Win Rate (%)")
    ax_right.grid(True, axis="y", linestyle=":", alpha=0.6)
    ax_right.legend(loc="upper center", bbox_to_anchor=(0.5, -0.24), ncol=3, frameon=False)
    fig.suptitle("SIGNAL / NOISE Balance Sweep — Frontier & Faction Mix", fontsize=13, fontweight="bold")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout(rect=[0, 0.08, 1, 0.94])
    fig.savefig(out_path)
    print(f"Saved 2-panel plot to {out_path}")
    if show:
        plt.show()
    plt.close(fig)


def tie_aware_ci95_pct(win_rate_pct: float, n_games: int, z: float = 1.96) -> float:
    if n_games <= 0:
        return 0.0
    probability = min(1.0, max(0.0, win_rate_pct / 100.0))
    standard_error = math.sqrt(probability * (1.0 - probability) / n_games) * 100.0
    return z * standard_error


def build_markdown_summary_table(pareto_rows: List[Dict]) -> str:
    if not pareto_rows:
        return "_No Pareto-optimal configurations found._"
    lines = [
        "| Rank | Config | Spread | Audits/G | Catch % | Price Std | Cart (95% CI) | Broker (95% CI) | Saboteur (95% CI) | Architect (95% CI) |",
        "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for index, row in enumerate(pareto_rows, start=1):
        faction_cells = []
        for faction in FACTIONS:
            win_rate = row["win_rates"][faction]
            ci = tie_aware_ci95_pct(win_rate, row["n_games"])
            faction_cells.append(f"{win_rate:.1f}% (±{ci:.1f})")
        lines.append(
            f"| P{index} | `{row['label']}` | {row['spread']:.1f}% | "
            f"{row['audits']:.2f} | {row['catch_rate']:.1f}% | "
            f"{row['price_std']:.2f} | {faction_cells[0]} | {faction_cells[1]} | "
            f"{faction_cells[2]} | {faction_cells[3]} |"
        )
    return "\n".join(lines)


def plot_pareto_and_winrates_with_ci(
    csv_path: Path = Path("artifacts/signal_noise_sweep.csv"),
    out_path: Path = Path("artifacts/pareto_and_winrates_ci.png"),
    md_out_path: Optional[Path] = Path("artifacts/pareto_summary.md"),
    show: bool = False,
) -> str:
    rows = _load_rows(csv_path)
    pareto_sorted, dominated = _split_rows(rows)
    fig, (ax_left, ax_right) = plt.subplots(1, 2, figsize=(15.5, 6.4), dpi=150)

    if dominated:
        ax_left.scatter(
            [row["spread"] for row in dominated],
            [row["price_std"] for row in dominated],
            c="#94a3b8",
            s=70,
            alpha=0.75,
            label="Dominated",
            zorder=2,
        )
    if pareto_sorted:
        ax_left.plot(
            [row["spread"] for row in pareto_sorted],
            [row["price_std"] for row in pareto_sorted],
            color="#0ea5e9",
            linestyle="--",
            linewidth=1.5,
            alpha=0.85,
            zorder=3,
        )
        ax_left.scatter(
            [row["spread"] for row in pareto_sorted],
            [row["price_std"] for row in pareto_sorted],
            c="#0284c7",
            s=115,
            edgecolors="#0f172a",
            linewidths=1.0,
            label="Pareto-optimal",
            zorder=4,
        )
        for index, row in enumerate(pareto_sorted, start=1):
            ax_left.annotate(
                f"P{index}: {row['label']}\n(aud={row['audits']:.1f})",
                xy=(row["spread"], row["price_std"]),
                xytext=(8, 6),
                textcoords="offset points",
                fontsize=7.5,
                color="#0f172a",
            )

    ax_left.set_title("Pareto Frontier (Spread vs. Price Volatility)")
    ax_left.set_xlabel("Win-Rate Spread (max - min faction %, lower is better)")
    ax_left.set_ylabel("Market Price Std Dev (CR, lower is better)")
    ax_left.grid(True, linestyle=":", alpha=0.6)
    ax_left.legend(loc="upper right")

    if pareto_sorted:
        x_positions = list(range(len(pareto_sorted)))
        labels = [f"P{i}: {row['label']}" for i, row in enumerate(pareto_sorted, start=1)]
        bottoms = [0.0] * len(pareto_sorted)
        offsets = {"Cartographer": -0.18, "Broker": -0.06, "Saboteur": 0.06, "Architect": 0.18}
        for faction in FACTIONS:
            values = [row["win_rates"][faction] for row in pareto_sorted]
            cis = [
                tie_aware_ci95_pct(value, row["n_games"])
                for value, row in zip(values, pareto_sorted)
            ]
            centers = [bottom + value / 2.0 for bottom, value in zip(bottoms, values)]
            error_low = [min(ci, value / 2.0) for ci, value in zip(cis, values)]
            error_high = [min(ci, value / 2.0) for ci, value in zip(cis, values)]
            ax_right.bar(
                x_positions,
                values,
                bottom=bottoms,
                width=0.62,
                color=FACTION_COLORS[faction],
                edgecolor="#ffffff",
                linewidth=0.8,
                label=faction,
            )
            ax_right.errorbar(
                [x + offsets[faction] for x in x_positions],
                centers,
                yerr=[error_low, error_high],
                fmt="none",
                ecolor="#0f172a",
                elinewidth=1.1,
                capsize=2.5,
                alpha=0.85,
                zorder=5,
            )
            bottoms = [bottom + value for bottom, value in zip(bottoms, values)]
        ax_right.axhline(25.0, color="#334155", linestyle=":", linewidth=1.2, label="Equal share (25%)")
        ax_right.set_xticks(x_positions)
        ax_right.set_xticklabels(labels, rotation=25, ha="right", fontsize=8.5)
        ax_right.set_ylim(0, max(105.0, max(bottoms) * 1.05))
    else:
        ax_right.text(0.5, 0.5, "No Pareto-optimal rows found", ha="center", va="center")

    ax_right.set_title("Faction Win-Rate Share (95% Tie-Aware CI)")
    ax_right.set_ylabel("Win Rate (%)")
    ax_right.grid(True, axis="y", linestyle=":", alpha=0.6)
    ax_right.legend(loc="upper center", bbox_to_anchor=(0.5, -0.25), ncol=3, frameon=False)
    fig.suptitle("SIGNAL / NOISE Balance Sweep — Frontier & Faction Mix", fontsize=13, fontweight="bold")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout(rect=[0, 0.08, 1, 0.94])
    fig.savefig(out_path)
    print(f"Saved 2-panel plot to {out_path}")

    markdown = build_markdown_summary_table(pareto_sorted)
    if md_out_path is not None:
        md_out_path.parent.mkdir(parents=True, exist_ok=True)
        md_out_path.write_text(markdown + "\n", encoding="utf-8")
        print(f"Saved Markdown summary to {md_out_path}")
    print("\n" + markdown)
    if show:
        plt.show()
    plt.close(fig)
    return markdown
