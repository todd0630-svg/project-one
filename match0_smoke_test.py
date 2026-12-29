import json
import random
from pathlib import Path

from signal_noise.agents import LLMAgent
from signal_noise.engine import BalanceConfig, GameState
from signal_noise.league import ReplayLogger, SeatAssignment, rotate_seats


FACTIONS = ["Cartographer", "Broker", "Saboteur", "Architect"]
MODEL_IDS = ["model-a", "model-b", "model-c", "model-d"]


def mock_transport(model_id: str):
    def transport(system_prompt: str, observation_json: str) -> str:
        observation = json.loads(observation_json)
        rng = random.Random(
            observation["round"] * 1000
            + (MODEL_IDS.index(model_id) + 1) * 100
            + sum(
                observation["self"]["owned_hexes"][0]
                if observation["self"]["owned_hexes"]
                else [0, 0]
            )
        )
        self_info = observation["self"]
        available = observation["available_actions"]
        claims = []
        diplomacy = []
        opponents = [
            name
            for name in ("AI_1", "AI_2", "AI_3", "AI_4")
            if name != self_info["name"]
        ]

        if self_info["bandwidth_limit"] >= 2 and opponents and rng.random() < 0.65:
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

        if self_info["bandwidth_limit"] > len(diplomacy) and self_info["credits"] >= 1:
            target = rng.choice(
                [item["hex"] for item in observation["board_view"]["visible_truth"]]
                or [[0, 0]]
            )
            bluff = (
                self_info["faction"] == "Saboteur"
                and rng.random() < 0.6
            ) or rng.random() < 0.25
            claimed_owner = rng.choice(opponents + [None]) if bluff else self_info["name"]
            claims.append({
                "target_hex": target,
                "claimed_owner": claimed_owner,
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
            "private_notes": (
                f"{model_id} r={observation['round']} "
                f"cr={self_info['credits']} "
                f"rep={len(observation.get('public_reputation', {}))}"
            ),
        }
        return json.dumps(payload)

    return transport


def run_match_zero(
    match_index: int = 0,
    rounds: int = 8,
    seed: int = 4201,
    replay_path: Path = Path("artifacts/match0_replay.jsonl"),
) -> dict:
    replay_path.parent.mkdir(parents=True, exist_ok=True)
    logger = ReplayLogger(replay_path)
    assignments = [
        SeatAssignment(
            model_id=model_id,
            prompt_id=f"prompt-{model_id}",
            transport_fn=mock_transport(model_id),
            system_prompt=f"Mock model {model_id}",
        )
        for model_id in MODEL_IDS
    ]
    rotated = rotate_seats(assignments, match_index)
    faction_to_assignment = {
        faction: assignment
        for faction, assignment in rotated.items()
    }

    def agent_factory(name: str, faction: str):
        assignment = faction_to_assignment[faction]
        return LLMAgent(
            name=name,
            faction=faction,
            transport_fn=assignment.transport_fn,
            model_id=assignment.model_id,
            system_prompt=assignment.system_prompt,
            timeout_seconds=1.5,
        )

    game = GameState(
        agent_factory=agent_factory,
        seed=seed,
        active_laws=["Anti-Monopoly", "Open Telemetry", "High Stakes Bluff"],
        config=BalanceConfig(),
        replay_logger=logger,
        game_id=f"sn_match0_{match_index:03d}",
    )
    for _ in range(rounds):
        game.run_round()
    metrics = game.score_and_finish()
    diplomacy = game.diplomacy_tracker.summarize()

    print(f"=== MATCH 0 COMPLETE | Replay -> {replay_path} ===")
    print("\n[Scoreboard & Seat Assignment]")
    seat_map = {
        agent.faction: {"seat": name, "model_id": agent.model_id}
        for name, agent in game.agents.items()
    }
    for faction, score in sorted(metrics.scores.items(), key=lambda item: -item[1]):
        seat = seat_map[faction]
        print(
            f"  {seat['seat']} ({faction:12s} | "
            f"{seat['model_id']}): {score:3d} OAS"
        )

    print("\n[Reputation Ledger]")
    for name, reputation in diplomacy["reputation"].items():
        print(
            f"  {name}: made={reputation['made']} "
            f"honored={reputation['honored']} "
            f"betrayed={reputation['betrayed']} "
            f"rel={reputation['reliability']:.2f} "
            f"bluffs={reputation['bluffs_caught']}"
        )

    print(f"\n[Betrayals Logged]: {len(diplomacy['betrayals'])}")
    for betrayal in diplomacy["betrayals"]:
        print(
            f"  R{betrayal['round']} {betrayal['betrayer']} -> "
            f"{betrayal['victim']}: {betrayal['reason']}"
        )

    print("\n[Seat Rotation]")
    for faction in FACTIONS:
        assignment = faction_to_assignment[faction]
        print(f"  {faction:12s}: {assignment.model_id}")

    return {
        "scoreboard": metrics.scores,
        "winners": metrics.winners,
        "diplomacy": diplomacy,
        "replay_path": str(replay_path),
    }


if __name__ == "__main__":
    run_match_zero(match_index=0, rounds=8, seed=4201)
