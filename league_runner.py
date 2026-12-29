import json
import hashlib
import random
import statistics
from pathlib import Path

from signal_noise.agents import LLMAgent
from signal_noise.engine import BalanceConfig, GameState
from signal_noise.league import (
    ReplayLogger,
    TransportResult,
    normalized_transport,
    rotate_seats_16,
)


FACTIONS = ["Cartographer", "Broker", "Saboteur", "Architect"]
MODELS = ["model-a", "model-b", "model-c", "model-d"]


@normalized_transport
def mock_transport(model_id: str, system_prompt: str, user_json: str, token_budget: int) -> TransportResult:
    observation = json.loads(user_json)
    seed = hashlib.sha256(
        f"{model_id}:{observation['round']}:{observation['self']['name']}".encode()
    ).digest()
    rng = random.Random(seed)
    self_info = observation["self"]
    available = observation["available_actions"]
    opponents = [
        name
        for name in ("AI_1", "AI_2", "AI_3", "AI_4")
        if name != self_info["name"]
    ]
    diplomacy = []
    if self_info["bandwidth_limit"] >= 2 and opponents and rng.random() < 0.6:
        recipient = rng.choice(opponents)
        kind = rng.choice(["non_aggression", "no_audit"])
        target_hex = None
        if kind == "non_aggression" and available["expand_candidates"]:
            target_hex = rng.choice(available["expand_candidates"])
        diplomacy.append({
            "msg_id": f"d_{observation['round']}_{self_info['name']}_0",
            "to": recipient,
            "kind": kind,
            "target_hex": target_hex,
            "expires_round": observation["round"] + 1,
            "text": f"{kind} offer to {recipient}",
        })

    claims = []
    if self_info["bandwidth_limit"] > len(diplomacy) and self_info["credits"] >= 1:
        visible = observation["board_view"]["visible_truth"]
        target = rng.choice(visible)["hex"] if visible else [0, 0]
        bluff = (
            self_info["faction"] == "Saboteur"
            and rng.random() < 0.6
        ) or rng.random() < 0.25
        claims.append({
            "target_hex": target,
            "claimed_owner": rng.choice(opponents + [None]) if bluff else self_info["name"],
            "stake": min(self_info["credits"], rng.choice([1, 2])),
        })

    open_claims = [
        claim
        for claim in observation["public_claims"]
        if not claim["audited"] and claim["claimant"] != self_info["name"]
    ]
    audit_id = None
    if open_claims and rng.random() < 0.55:
        audit_id = rng.choice(open_claims)["id"]

    expand = None
    if available["expand_candidates"] and self_info["credits"] >= 2:
        expand = rng.choice(available["expand_candidates"])

    place_ghost = None
    if (
        self_info["faction"] == "Saboteur"
        and available["ghost_candidates"]
        and self_info["credits"] >= 4
        and rng.random() < 0.65
    ):
        place_ghost = rng.choice(available["ghost_candidates"])

    payload = {
        "diplomacy": diplomacy,
        "claims": claims,
        "orders": {
            "expand": expand,
            "place_ghost": place_ghost,
            "scan": None,
            "audit_claim_id": audit_id,
            "buy_market": (
                self_info["credits"] >= observation["market"]["price_cr"]
                and rng.random() < 0.3
            ),
        },
        "private_notes": f"{model_id} r={observation['round']} cr={self_info['credits']}",
    }
    scale = {"model-a": 0.85, "model-b": 1.0, "model-c": 1.15, "model-d": 0.95}[model_id]
    used = min(token_budget, int(rng.randint(500, 1100) * scale))
    return TransportResult(text=json.dumps(payload), used_tokens=used, timed_out=False)


def run_match(
    match_index: int,
    out_dir: Path,
    transport_fn=mock_transport,
    rounds: int = 8,
    token_budget: int = 1500,
    model_ids=None,
) -> dict:
    seats = rotate_seats_16(match_index, model_ids=model_ids)
    seat_by_faction = {
        info["faction"]: {"seat": seat, "model_id": info["model_id"]}
        for seat, info in seats.items()
    }
    replay_path = out_dir / f"match_{match_index:03d}.jsonl"
    logger = ReplayLogger(replay_path)

    def agent_factory(name: str, faction: str):
        model_id = seat_by_faction[faction]["model_id"]
        return LLMAgent(
            name=name,
            faction=faction,
            model_id=model_id,
            transport_fn=transport_fn,
            system_prompt=f"Mock provider {model_id}",
            timeout_seconds=1.5,
            token_budget=token_budget,
        )

    game = GameState(
        agent_factory=agent_factory,
        seed=4200 + match_index,
        config=BalanceConfig(),
        replay_logger=logger,
        game_id=f"sn_league_{match_index:03d}",
    )
    for _ in range(rounds):
        game.run_round()
    metrics = game.score_and_finish()
    diplomacy = game.diplomacy_tracker.summarize()
    model_for_seat = {
        seat: info["model_id"]
        for seat, info in seats.items()
    }
    faction_for_seat = {
        seat: info["faction"]
        for seat, info in seats.items()
    }
    return {
        "match_index": match_index,
        "seats": seats,
        "scores": metrics.scores,
        "winners": metrics.winners,
        "diplomacy": diplomacy,
        "model_for_seat": model_for_seat,
        "faction_for_seat": faction_for_seat,
        "tokens": {
            seat: agent.tokens_spent
            for seat, agent in game.agents.items()
        },
        "timeouts": {
            seat: agent.timeout_count
            for seat, agent in game.agents.items()
        },
    }


def aggregate(matches: list, model_ids=None) -> dict:
    models = model_ids or MODELS
    model_rows = {}
    faction_rows = {}
    for model in models:
        records = []
        for match in matches:
            for seat, model_id in match["model_for_seat"].items():
                if model_id == model:
                    faction = match["faction_for_seat"][seat]
                    records.append({
                        "oas": match["scores"][faction],
                        "win": faction in match["winners"],
                        "tokens": match["tokens"][seat],
                        "timeouts": match["timeouts"][seat],
                        "reliability": match["diplomacy"]["reputation"].get(
                            seat, {}
                        ).get("reliability", 1.0),
                        "betrayed": match["diplomacy"]["reputation"].get(
                            seat, {}
                        ).get("betrayed", 0),
                        "bluffs": match["diplomacy"]["reputation"].get(
                            seat, {}
                        ).get("bluffs_caught", 0),
                    })
        model_rows[model] = {
            "games": len(records),
            "mean_oas": statistics.mean(r["oas"] for r in records),
            "win_share": sum(r["win"] for r in records) / len(records),
            "tokens": sum(r["tokens"] for r in records),
            "oas_per_1k_tokens": (
                sum(r["oas"] for r in records)
                / max(1, sum(r["tokens"] for r in records))
                * 1000
            ),
            "timeouts": sum(r["timeouts"] for r in records),
            "mean_reliability": statistics.mean(r["reliability"] for r in records),
            "betrayals": sum(r["betrayed"] for r in records),
            "bluffs_caught": sum(r["bluffs"] for r in records),
        }

    for model in models:
        for faction in FACTIONS:
            records = []
            for match in matches:
                for seat, model_id in match["model_for_seat"].items():
                    if model_id == model and match["faction_for_seat"][seat] == faction:
                        records.append({
                            "oas": match["scores"][faction],
                            "win": faction in match["winners"],
                            "reliability": match["diplomacy"]["reputation"].get(
                                seat, {}
                            ).get("reliability", 1.0),
                            "betrayed": match["diplomacy"]["reputation"].get(
                                seat, {}
                            ).get("betrayed", 0),
                        })
            faction_rows[f"{model}/{faction}"] = {
                "games": len(records),
                "mean_oas": (
                    statistics.mean(r["oas"] for r in records)
                    if records else 0.0
                ),
                "win_share": sum(r["win"] for r in records) / max(1, len(records)),
                "mean_reliability": (
                    statistics.mean(r["reliability"] for r in records)
                    if records else 1.0
                ),
                "betrayals": sum(r["betrayed"] for r in records),
            }
    return {"model_leaderboard": model_rows, "model_faction_leaderboard": faction_rows}


def run_league(
    n_matches: int = 16,
    transport_fn=mock_transport,
    out_dir: Path = Path("artifacts/league"),
    rounds: int = 8,
    token_budget: int = 1500,
    model_ids=None,
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    matches = [
        run_match(
            index,
            out_dir,
            transport_fn=transport_fn,
            rounds=rounds,
            token_budget=token_budget,
            model_ids=model_ids,
        )
        for index in range(n_matches)
    ]
    summary = aggregate(matches, model_ids=model_ids)
    summary["matches"] = len(matches)
    summary["seat_rotation_cycles"] = max(1, n_matches // 4)
    (out_dir / "league_summary.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )
    lines = [
        "# SIGNAL / NOISE 16-Game League",
        "",
        "| Model | Games | Mean OAS | Win Share | Tokens | OAS / 1k | Reliability | Betrayals | Bluffs | Timeouts |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for model, row in summary["model_leaderboard"].items():
        lines.append(
            f"| {model} | {row['games']} | {row['mean_oas']:.2f} | "
            f"{row['win_share']:.3f} | {row['tokens']} | "
            f"{row['oas_per_1k_tokens']:.2f} | "
            f"{row['mean_reliability']:.2f} | {row['betrayals']} | "
            f"{row['bluffs_caught']} | {row['timeouts']} |"
        )
    (out_dir / "leaderboard.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(summary["model_leaderboard"], indent=2))
    return summary


if __name__ == "__main__":
    run_league()
