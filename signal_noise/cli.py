import argparse
import json
import random
from pathlib import Path

from .engine import GameState
from .simulation import (
    export_csv,
    export_json,
    export_sweep_csv,
    run_monte_carlo,
    run_sweep,
)
from .plotting import (
    plot_pareto_frontier,
    plot_pareto_and_winrates,
    plot_pareto_and_winrates_with_ci,
)


def print_summary(summary):
    print(
        f"=== MONTE CARLO SUMMARY "
        f"({summary['config']['n_games']} games x "
        f"{summary['config']['rounds']} rounds, "
        f"seed={summary['config']['seed']}) ==="
    )
    print("\n[Faction Performance]")
    print(f"{'Faction':14s} {'WinRate':>8s} {'ExactW':>7s} {'MeanOAS':>8s} {'StdOAS':>8s} {'Min/Max':>11s}")
    for faction, row in summary["factions"].items():
        print(
            f"{faction:14s} "
            f"{row['win_share']:7.1f}% "
            f"{row['exact_wins']:7d} "
            f"{row['mean_oas']:8.2f} "
            f"{row['std_oas']:8.2f} "
            f"{row['min_oas']:5d}/{row['max_oas']:<5d}"
        )

    epistemic = summary["epistemic"]
    print("\n[Audit & Epistemic Telemetry]")
    print(f"  Claims / game (round):      {epistemic['claims_per_game']:.2f} ({epistemic['claims_per_round']:.2f})")
    print(f"  Audits resolved / game:     {epistemic['audits_resolved_per_game']:.2f}")
    print(f"  Audit attempt -> resolve:   {epistemic['audit_attempt_to_resolve'] * 100:.1f}%")
    print(f"  Bluffs caught / resolved:   {epistemic['bluffs_caught_per_resolved_audit'] * 100:.1f}%")
    print(f"  Tie games:                  {epistemic['tied_games']}")

    market = summary["market"]
    print("\n[Bonding-Curve Stability]")
    print(f"  Overall price mean / std:   {market['mean_price']:.2f} / {market['std_price']:.2f} CR")
    print(f"  Final R8 price min/med/max: {market['final_min']} / {market['final_median']:.1f} / {market['final_max']} CR")
    print(f"  Step delta mean / std:      {market['step_delta_mean']:+.3f} / {market['step_delta_std']:.3f} CR")
    print(f"  Share of states at floor(2):{market['floor_share'] * 100:6.1f}%")
    print("  Mean price R0..R8:         ", " -> ".join(f"{price:.1f}" for price in market["mean_price_trajectory"]))

    print("\n[Ghost Triggers]")
    for faction, mean in summary["ghosts"].items():
        print(f"  {faction:14s} mean={mean:.2f}")


def print_sweep(summary):
    print(
        f"=== PARETO SWEEP ({summary['config']['pareto_configurations']}/"
        f"{summary['config']['configs_evaluated']} Pareto-optimal x "
        f"{summary['config']['n_games']} games, sorted by win-rate spread) ==="
    )
    header = (
        f"{'P':1s} {'Config':28s} | {'Cart':>5s} {'Brok':>5s} {'Sab':>5s} {'Arch':>5s} | "
        f"{'Sprd':>5s} {'Aud/G':>5s} {'Catch%':>6s} | {'PMean':>5s} {'PStd':>5s} {'Flr%':>5s}"
    )
    print(header)
    print("-" * len(header))
    for row in summary["rows"]:
        rates = row["win_rates"]
        print(
            f"{'*' if row['is_pareto'] else ' '} "
            f"{row['label']:28s} | "
            f"{rates['Cartographer']:4.1f}% {rates['Broker']:4.1f}% "
            f"{rates['Saboteur']:4.1f}% {rates['Architect']:4.1f}% | "
            f"{row['spread_pts']:4.1f}% {row['audits_per_game']:5.2f} "
            f"{row['bluff_catch_rate']:5.1f}% | "
            f"{row['mean_price']:5.2f} {row['price_std']:5.2f} "
            f"{row['floor_share']:4.1f}%"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="SIGNAL / NOISE simulator")
    parser.add_argument("--games", type=int, default=100)
    parser.add_argument("--rounds", type=int, default=8)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--json", type=str)
    parser.add_argument("--csv", type=str)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--sweep", action="store_true")
    parser.add_argument("--plot", action="store_true")
    parser.add_argument("--plot-csv", type=str, default="outputs/pareto100.csv")
    parser.add_argument("--plot-out", type=str, default="artifacts/pareto_and_winrates_ci.png")
    parser.add_argument("--plot-md", type=str, default="artifacts/pareto_summary.md")
    args = parser.parse_args()

    if args.live:
        random.seed(args.seed)
        game = GameState(seed=args.seed)
        for _ in range(args.rounds):
            print(json.dumps(game.run_round(), indent=2))
        metrics = game.score_and_finish()
        print(json.dumps({
            "scores": metrics.scores,
            "winners": metrics.winners,
            "tie": metrics.tie_winners,
        }, indent=2))
        return

    if args.plot:
        csv_path = __import__("pathlib").Path(args.plot_csv)
        plot_pareto_frontier(csv_path, Path("artifacts/pareto_frontier.png"))
        plot_pareto_and_winrates(csv_path, Path("artifacts/pareto_and_winrates.png"))
        plot_pareto_and_winrates_with_ci(
            csv_path,
            __import__("pathlib").Path(args.plot_out),
            __import__("pathlib").Path(args.plot_md),
        )
        return

    if args.sweep:
        summary = run_sweep(args.games, args.rounds, args.seed)
        print_sweep(summary)
    else:
        summary = run_monte_carlo(args.games, args.rounds, args.seed)
        print_summary(summary)

    if args.json:
        export_json(summary, __import__("pathlib").Path(args.json))
    if args.csv:
        if args.sweep:
            export_sweep_csv(summary, __import__("pathlib").Path(args.csv))
        else:
            export_csv(summary, __import__("pathlib").Path(args.csv))


if __name__ == "__main__":
    main()
