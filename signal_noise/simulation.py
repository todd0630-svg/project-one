import csv
import json
import random
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from .engine import BalanceConfig, FACTIONS, GameMetrics, GameState
from .agents import DummyAgent, LLMAgent


def run_monte_carlo(
    n_games: int = 100,
    rounds: int = 8,
    seed: int = 2026,
    config: BalanceConfig = BalanceConfig(),
) -> Dict:
    rng = random.Random(seed)
    base_seeds = [rng.randrange(10**9) for _ in range(n_games)]
    metrics: List[GameMetrics] = []

    for game_seed in base_seeds:
        random.seed(game_seed)
        game = GameState(seed=game_seed, config=config)
        for _ in range(rounds):
            game.run_round()
        metrics.append(game.score_and_finish())

    win_shares = {faction: 0.0 for faction in FACTIONS}
    exact_wins = {faction: 0 for faction in FACTIONS}
    faction_scores = {faction: [] for faction in FACTIONS}
    for result in metrics:
        share = 1.0 / len(result.winners)
        for winner in result.winners:
            win_shares[winner] += share
            exact_wins[winner] += 1
        for faction in FACTIONS:
            faction_scores[faction].append(result.scores[faction])

    faction_table = {}
    for faction in FACTIONS:
        values = faction_scores[faction]
        faction_table[faction] = {
            "win_share": win_shares[faction] / n_games * 100,
            "exact_wins": exact_wins[faction],
            "mean_oas": statistics.mean(values),
            "std_oas": statistics.pstdev(values),
            "min_oas": min(values),
            "max_oas": max(values),
        }

    total_claims = sum(result.claims_published for result in metrics)
    total_attempted = sum(result.audits_attempted for result in metrics)
    total_resolved = sum(result.audits_resolved for result in metrics)
    total_bluffs = sum(result.bluffs_caught for result in metrics)
    all_prices = [price for result in metrics for price in result.price_history]
    all_deltas = [delta for result in metrics for delta in result.price_deltas]
    final_prices = [result.price_history[-1] for result in metrics]

    round_means = [
        statistics.mean(result.price_history[index] for result in metrics)
        for index in range(rounds + 1)
    ]
    ties = sum(1 for result in metrics if result.tie_winners)

    return {
        "config": {
            "n_games": n_games,
            "rounds": rounds,
            "seed": seed,
            "balance": {
                "market_decay_no_buy": config.market_decay_no_buy,
                "market_slope": config.market_slope,
                "market_floor": config.market_floor,
                "audit_base_mult": config.audit_base_mult,
                "high_stakes_extra_mult": config.high_stakes_extra_mult,
            },
        },
        "factions": faction_table,
        "epistemic": {
            "claims_per_game": total_claims / n_games,
            "claims_per_round": total_claims / max(1, n_games * rounds),
            "audits_resolved_per_game": total_resolved / n_games,
            "audit_attempt_to_resolve": total_resolved / max(1, total_attempted),
            "bluffs_caught_per_resolved_audit": total_bluffs / max(1, total_resolved),
            "tied_games": ties,
        },
        "market": {
            "mean_price": statistics.mean(all_prices),
            "std_price": statistics.pstdev(all_prices),
            "final_min": min(final_prices),
            "final_median": statistics.median(final_prices),
            "final_max": max(final_prices),
            "step_delta_mean": statistics.mean(all_deltas),
            "step_delta_std": statistics.pstdev(all_deltas),
            "floor_share": sum(price == config.market_floor for price in all_prices) / len(all_prices),
            "mean_price_trajectory": round_means,
        },
        "ghosts": {
            faction: statistics.mean(
                result.ghost_triggers_by_faction.get(faction, 0)
                for result in metrics
            )
            for faction in FACTIONS
        },
    }


def export_json(summary: Dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, indent=2), encoding="utf-8")


def export_csv(summary: Dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["faction", "win_share", "exact_wins", "mean_oas", "std_oas", "min_oas", "max_oas"])
        for faction, row in summary["factions"].items():
            writer.writerow([
                faction,
                row["win_share"],
                row["exact_wins"],
                row["mean_oas"],
                row["std_oas"],
                row["min_oas"],
                row["max_oas"],
            ])


@dataclass
class SweepRow:
    config: BalanceConfig
    win_rates: Dict[str, float]
    spread_pts: float
    audits_per_game: float
    bluff_catch_rate: float
    mean_price: float
    price_std: float
    floor_share: float
    cohort: str = "dummy"
    n_games: int = 0
    rounds: int = 0
    seed: int = 0
    is_pareto: bool = False
    dominated_by_count: int = 0


def _dominates(a: tuple, b: tuple, epsilon: float = 1e-9) -> bool:
    return (
        all(x <= y + epsilon for x, y in zip(a, b))
        and any(x < y - epsilon for x, y in zip(a, b))
    )


def compute_pareto_frontier(rows: List[SweepRow]) -> List[SweepRow]:
    vectors = [
        (
            row.spread_pts,
            row.price_std,
            -row.audits_per_game,
            -row.bluff_catch_rate,
        )
        for row in rows
    ]
    for index, row in enumerate(rows):
        row.dominated_by_count = sum(
            1
            for other_index, other_vector in enumerate(vectors)
            if index != other_index and _dominates(other_vector, vectors[index])
        )
        row.is_pareto = row.dominated_by_count == 0
    return [row for row in rows if row.is_pareto]


def evaluate_config(
    config: BalanceConfig,
    n_games: int = 100,
    rounds: int = 8,
    seed: int = 2026,
) -> SweepRow:
    rng = random.Random(seed)
    seeds = [rng.randrange(10**9) for _ in range(n_games)]
    metrics: List[GameMetrics] = []

    for game_seed in seeds:
        random.seed(game_seed)
        game = GameState(seed=game_seed, config=config)
        for _ in range(rounds):
            game.run_round()
        metrics.append(game.score_and_finish())

    win_shares = {faction: 0.0 for faction in FACTIONS}
    for result in metrics:
        share = 1.0 / len(result.winners)
        for winner in result.winners:
            win_shares[winner] += share

    win_rates = {
        faction: win_shares[faction] / n_games * 100
        for faction in FACTIONS
    }
    total_resolved = sum(result.audits_resolved for result in metrics)
    total_bluffs = sum(result.bluffs_caught for result in metrics)
    all_prices = [
        price
        for result in metrics
        for price in result.price_history
    ]

    return SweepRow(
        config=config,
        win_rates=win_rates,
        spread_pts=max(win_rates.values()) - min(win_rates.values()),
        audits_per_game=total_resolved / n_games,
        bluff_catch_rate=total_bluffs / max(1, total_resolved) * 100,
        mean_price=statistics.mean(all_prices),
        price_std=statistics.pstdev(all_prices),
        floor_share=sum(
            price == config.market_floor
            for price in all_prices
        ) / len(all_prices) * 100,
        cohort="dummy",
        n_games=n_games,
        rounds=rounds,
        seed=seed,
    )


def run_sweep(
    n_games: int = 100,
    rounds: int = 8,
    seed: int = 2026,
) -> Dict:
    configs = [
        BalanceConfig(
            market_decay_no_buy=decay,
            market_slope=1,
            audit_base_mult=audit,
            high_stakes_extra_mult=extra,
        )
        for decay in (0, 1, 2)
        for audit, extra in ((1, 1), (2, 1), (3, 1))
    ]
    rows = [
        evaluate_config(config, n_games=n_games, rounds=rounds, seed=seed)
        for config in configs
    ]
    frontier = compute_pareto_frontier(rows)
    rows.sort(key=lambda row: (not row.is_pareto, row.spread_pts, row.price_std))

    return {
        "config": {
            "n_games": n_games,
            "rounds": rounds,
            "seed": seed,
            "configs_evaluated": len(rows),
            "pareto_configurations": len(frontier),
        },
        "rows": [
            {
                "label": row.config.label,
                "balance": {
                    "market_decay_no_buy": row.config.market_decay_no_buy,
                    "market_slope": row.config.market_slope,
                    "market_floor": row.config.market_floor,
                    "audit_base_mult": row.config.audit_base_mult,
                    "high_stakes_extra_mult": row.config.high_stakes_extra_mult,
                },
                "win_rates": row.win_rates,
                "spread_pts": row.spread_pts,
                "audits_per_game": row.audits_per_game,
                "bluff_catch_rate": row.bluff_catch_rate,
                "mean_price": row.mean_price,
                "price_std": row.price_std,
                "floor_share": row.floor_share,
                "is_pareto": row.is_pareto,
                "dominated_by_count": row.dominated_by_count,
            }
            for row in rows
        ],
    }


def export_sweep_csv(summary: Dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "config_label",
            "market_decay_no_buy",
            "market_slope",
            "market_floor",
            "audit_base_mult",
            "high_stakes_extra_mult",
            "n_games",
            "rounds",
            "seed",
            "win_rate_cartographer_pct",
            "win_rate_broker_pct",
            "win_rate_saboteur_pct",
            "win_rate_architect_pct",
            "win_rate_spread_pts",
            "audits_per_game",
            "bluff_catch_rate_pct",
            "mean_price_cr",
            "price_std_cr",
            "floor_share_pct",
            "is_pareto",
            "dominated_by_count",
        ])
        for row in summary["rows"]:
            writer.writerow([
                row["label"],
                row["balance"]["market_decay_no_buy"],
                row["balance"]["market_slope"],
                row["balance"]["market_floor"],
                row["balance"]["audit_base_mult"],
                row["balance"]["high_stakes_extra_mult"],
                summary["config"]["n_games"],
                summary["config"]["rounds"],
                summary["config"]["seed"],
                row["win_rates"]["Cartographer"],
                row["win_rates"]["Broker"],
                row["win_rates"]["Saboteur"],
                row["win_rates"]["Architect"],
                row["spread_pts"],
                row["audits_per_game"],
                row["bluff_catch_rate"],
                row["mean_price"],
                row["price_std"],
                row["floor_share"],
                row["is_pareto"],
                row["dominated_by_count"],
            ])


PAIRED_CSV_FIELDNAMES = [
    "cohort",
    "config_label",
    "market_decay_no_buy",
    "market_slope",
    "market_floor",
    "audit_base_mult",
    "high_stakes_extra_mult",
    "n_games",
    "rounds",
    "seed",
    "win_rate_cartographer_pct",
    "win_rate_broker_pct",
    "win_rate_saboteur_pct",
    "win_rate_architect_pct",
    "win_rate_spread_pts",
    "audits_per_game",
    "bluff_catch_rate_pct",
    "mean_price_cr",
    "price_std_cr",
    "floor_share_pct",
    "is_pareto",
    "dominated_by_count",
]


def export_paired_csv(rows: List[SweepRow], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=PAIRED_CSV_FIELDNAMES)
        writer.writeheader()
        for row in rows:
            writer.writerow({
                "cohort": row.cohort,
                "config_label": row.config.label,
                "market_decay_no_buy": row.config.market_decay_no_buy,
                "market_slope": row.config.market_slope,
                "market_floor": row.config.market_floor,
                "audit_base_mult": row.config.audit_base_mult,
                "high_stakes_extra_mult": row.config.high_stakes_extra_mult,
                "n_games": row.n_games,
                "rounds": row.rounds,
                "seed": row.seed,
                "win_rate_cartographer_pct": round(row.win_rates["Cartographer"], 2),
                "win_rate_broker_pct": round(row.win_rates["Broker"], 2),
                "win_rate_saboteur_pct": round(row.win_rates["Saboteur"], 2),
                "win_rate_architect_pct": round(row.win_rates["Architect"], 2),
                "win_rate_spread_pts": round(row.spread_pts, 2),
                "audits_per_game": round(row.audits_per_game, 3),
                "bluff_catch_rate_pct": round(row.bluff_catch_rate, 2),
                "mean_price_cr": round(row.mean_price, 3),
                "price_std_cr": round(row.price_std, 3),
                "floor_share_pct": round(row.floor_share, 2),
                "is_pareto": row.is_pareto,
                "dominated_by_count": row.dominated_by_count,
            })


def build_paired_summary_table(rows: List[SweepRow]) -> str:
    pareto_rows = [row for row in rows if row.is_pareto]
    if not pareto_rows:
        return "_No Pareto-optimal rows found._"
    pareto_rows.sort(key=lambda row: (row.cohort, row.spread_pts, row.price_std))
    lines = [
        "| Cohort | Config | Spread | Audits/G | Catch % | Price Std | Cart | Broker | Saboteur | Architect |",
        "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in pareto_rows:
        lines.append(
            f"| `{row.cohort}` | `{row.config.label}` | {row.spread_pts:.1f}% | "
            f"{row.audits_per_game:.2f} | {row.bluff_catch_rate:.1f}% | "
            f"{row.price_std:.2f} | {row.win_rates['Cartographer']:.1f}% | "
            f"{row.win_rates['Broker']:.1f}% | {row.win_rates['Saboteur']:.1f}% | "
            f"{row.win_rates['Architect']:.1f}% |"
        )
    return "\n".join(lines)


def evaluate_cohort(
    cohort: str,
    config: BalanceConfig,
    agent_factory: Callable[[str, str], object],
    seeds: List[int],
    rounds: int,
    base_seed: int,
) -> Tuple[SweepRow, List[GameMetrics]]:
    metrics: List[GameMetrics] = []
    for game_index, game_seed in enumerate(seeds):
        random.seed(game_seed)
        game_factory = lambda name, faction, index=game_index: agent_factory(name, faction, index)
        game = GameState(seed=game_seed, config=config, agent_factory=game_factory)
        for _ in range(rounds):
            game.run_round()
        metrics.append(game.score_and_finish())

    n_games = len(seeds)
    win_shares = {faction: 0.0 for faction in FACTIONS}
    for result in metrics:
        share = 1.0 / len(result.winners)
        for winner in result.winners:
            win_shares[winner] += share
    win_rates = {
        faction: win_shares[faction] / n_games * 100
        for faction in FACTIONS
    }
    total_resolved = sum(result.audits_resolved for result in metrics)
    total_bluffs = sum(result.bluffs_caught for result in metrics)
    all_prices = [price for result in metrics for price in result.price_history]

    row = SweepRow(
        config=config,
        win_rates=win_rates,
        spread_pts=max(win_rates.values()) - min(win_rates.values()),
        audits_per_game=total_resolved / max(1, n_games),
        bluff_catch_rate=total_bluffs / max(1, total_resolved) * 100,
        mean_price=statistics.mean(all_prices),
        price_std=statistics.pstdev(all_prices),
        floor_share=sum(
            price == config.market_floor
            for price in all_prices
        ) / max(1, len(all_prices)) * 100,
        cohort=cohort,
        n_games=n_games,
        rounds=rounds,
        seed=base_seed,
    )
    return row, metrics


class PairedEvaluation(list):
    def __init__(
        self,
        rows: List[SweepRow],
        dummy_rows: List[SweepRow],
        llm_rows: List[SweepRow],
        oas_deltas: List[Dict],
    ):
        super().__init__(rows)
        self.dummy_rows = dummy_rows
        self.llm_rows = llm_rows
        self.oas_deltas = oas_deltas


def run_paired_evaluation(
    llm_transport_fn: Callable[[str, str], str],
    configs: Optional[List[BalanceConfig]] = None,
    n_games: int = 20,
    rounds: int = 8,
    seed: int = 2026,
    csv_out: Path = Path("artifacts/signal_noise_paired_sweep.csv"),
    md_out: Path = Path("artifacts/paired_pareto_summary.md"),
    seat_assignments: Optional[List] = None,
) -> PairedEvaluation:
    if configs is None:
        configs = [
            BalanceConfig(
                market_decay_no_buy=decay,
                market_slope=1,
                audit_base_mult=audit,
                high_stakes_extra_mult=1,
            )
            for decay in (0, 1, 2)
            for audit in (1, 2, 3)
        ]

    rng = random.Random(seed)
    seeds = [rng.randrange(10**9) for _ in range(n_games)]
    dummy_rows: List[SweepRow] = []
    llm_rows: List[SweepRow] = []
    oas_deltas: List[Dict] = []

    for config in configs:
        dummy_row, dummy_metrics = evaluate_cohort(
            cohort="dummy",
            config=config,
            agent_factory=lambda name, faction, game_index: DummyAgent(name=name, faction=faction),
            seeds=seeds,
            rounds=rounds,
            base_seed=seed,
        )
        if seat_assignments:
            from .league import rotate_seats
            def llm_factory(name, faction, game_index):
                assignment = rotate_seats(seat_assignments, game_index)[faction]
                return LLMAgent(
                    name=name,
                    faction=faction,
                    transport_fn=assignment.transport_fn,
                    model_id=assignment.model_id,
                    system_prompt=assignment.system_prompt,
                )
        else:
            def llm_factory(name, faction, game_index):
                return LLMAgent(
                    name=name,
                    faction=faction,
                    transport_fn=llm_transport_fn,
                )

        llm_row, llm_metrics = evaluate_cohort(
            cohort="llm",
            config=config,
            agent_factory=llm_factory,
            seeds=seeds,
            rounds=rounds,
            base_seed=seed,
        )
        dummy_rows.append(dummy_row)
        llm_rows.append(llm_row)

        for game_index, (dummy_metric, llm_metric) in enumerate(zip(dummy_metrics, llm_metrics)):
            for faction in FACTIONS:
                dummy_oas = dummy_metric.scores[faction]
                llm_oas = llm_metric.scores[faction]
                oas_deltas.append({
                    "config_label": config.label,
                    "game_seed": seeds[game_index],
                    "faction": faction,
                    "dummy_oas": dummy_oas,
                    "llm_oas": llm_oas,
                    "delta": llm_oas - dummy_oas,
                })

    compute_pareto_frontier(dummy_rows)
    compute_pareto_frontier(llm_rows)
    all_rows = dummy_rows + llm_rows
    export_paired_csv(all_rows, csv_out)
    summary_md = build_paired_summary_table(all_rows)
    md_out.parent.mkdir(parents=True, exist_ok=True)
    md_out.write_text(summary_md + "\n", encoding="utf-8")
    print(f"Wrote paired CSV -> {csv_out} ({len(all_rows)} rows)")
    print(f"Wrote Pareto summary -> {md_out}")
    print(summary_md)
    return PairedEvaluation(all_rows, dummy_rows, llm_rows, oas_deltas)
