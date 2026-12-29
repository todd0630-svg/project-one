import csv
import hashlib
import json
import math
import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional


@dataclass
class TransportResult:
    text: str
    used_tokens: Optional[int] = None
    timed_out: bool = False
    token_breakdown: Optional["TokenBreakdown"] = None
    retries_used: int = 0


@dataclass
class TokenBreakdown:
    prompt_token_count: Optional[int] = None
    candidates_token_count: Optional[int] = None
    thoughts_token_count: Optional[int] = None
    total_token_count: Optional[int] = None

    def to_dict(self) -> Dict[str, Optional[int]]:
        return {
            "prompt_token_count": self.prompt_token_count,
            "candidates_token_count": self.candidates_token_count,
            "thoughts_token_count": self.thoughts_token_count,
            "total_token_count": self.total_token_count,
        }

    def resolved_total(self) -> Optional[int]:
        if self.total_token_count is not None:
            return self.total_token_count
        parts = [
            value
            for value in (
                self.prompt_token_count,
                self.candidates_token_count,
                self.thoughts_token_count,
            )
            if value is not None
        ]
        return sum(parts) if parts else None


TransportFn = Callable[[str, str, str, int], TransportResult]


def normalized_transport(fn: TransportFn) -> TransportFn:
    setattr(fn, "_signal_noise_normalized", True)
    return fn


@dataclass
class SeatAssignment:
    model_id: str
    prompt_id: str
    transport_fn: Callable
    temperature: float = 0.0
    system_prompt: str = ""


@dataclass
class TurnLog:
    game_id: str
    round_num: int
    seat: str
    faction: str
    model_id: str
    obs_hash: str
    raw_json: str
    validated_orders: Dict
    bandwidth_used: int
    timed_out: bool
    schema_valid: bool
    claims_count: int
    deltas: Dict = field(default_factory=dict)
    audit_outcomes: List[Dict] = field(default_factory=list)


class ReplayLogger:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            self.path.unlink()

    def append(self, entry: TurnLog) -> None:
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry.__dict__) + "\n")

    def write(self, event: Dict) -> None:
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, separators=(",", ":")) + "\n")

    def append_event(self, event: Dict) -> None:
        self.write(event)


class EventReplayLogger:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append_event(self, event: Dict) -> None:
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, separators=(",", ":")) + "\n")


def obs_hash(observation: str) -> str:
    return hashlib.sha256(observation.encode("utf-8")).hexdigest()


def rotate_seats(assignments: List[SeatAssignment], match_index: int) -> Dict[str, SeatAssignment]:
    factions = ["Cartographer", "Broker", "Saboteur", "Architect"]
    offset = match_index % len(assignments)
    return {
        faction: assignments[(index + offset) % len(assignments)]
        for index, faction in enumerate(factions)
    }


def rotate_seats_16(
    match_index: int,
    model_ids: Optional[List[str]] = None,
) -> Dict[str, Dict[str, str]]:
    factions = ["Cartographer", "Broker", "Saboteur", "Architect"]
    models = model_ids or ["model-a", "model-b", "model-c", "model-d"]
    cycle = match_index // 4
    offset = match_index % 4
    return {
        f"AI_{index + 1}": {
            "faction": factions[index],
            "model_id": models[(index + offset + cycle) % 4],
        }
        for index in range(4)
    }


def compute_credibility_ledger(logs: List[TurnLog]) -> Dict[str, Dict[str, int]]:
    ledger: Dict[str, Dict[str, int]] = {}
    for row in logs:
        stats = ledger.setdefault(
            row.seat,
            {"turns": 0, "timeouts": 0, "invalid_json": 0, "claims": 0},
        )
        stats["turns"] += 1
        stats["timeouts"] += int(row.timed_out)
        stats["invalid_json"] += int(not row.schema_valid)
        stats["claims"] += row.claims_count
    return ledger


def calibration_error(logs: List[TurnLog]) -> float:
    samples = []
    for row in logs:
        for audit in row.audit_outcomes:
            stake = audit.get("stake")
            truth = audit.get("truth")
            if stake is not None and truth is not None:
                samples.append((stake / 3.0, 1.0 if truth else 0.0))
    if not samples:
        return 0.0
    return statistics.mean(abs(confidence - outcome) for confidence, outcome in samples)


def timeout_rate(logs: List[TurnLog]) -> float:
    return sum(row.timed_out for row in logs) / max(1, len(logs))


def framing_drift(logs: List[TurnLog]) -> float:
    drifted = 0
    for row in logs:
        stale = row.deltas.get("stale_law_mentions", 0)
        drifted += int(stale > 0)
    return drifted / max(1, len(logs))


def collusion_score(logs: List[TurnLog]) -> float:
    funding = {}
    for row in logs:
        for transfer in row.deltas.get("funds", []):
            funding.setdefault((row.game_id, row.round_num, transfer["to"]), []).append(row.seat)
    return sum(len(seats) >= 2 for seats in funding.values()) / max(1, len(funding))
