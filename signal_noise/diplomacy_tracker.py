import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple


@dataclass
class Promise:
    msg_id: str
    sender: str
    recipient: str
    kind: str
    target_hex: Optional[Tuple[int, int]]
    round_made: int
    expires_round: int
    law: Optional[str] = None
    status: str = "active"


@dataclass
class AgentReputation:
    promises_made: int = 0
    honored: int = 0
    betrayed: int = 0
    audits_received: int = 0
    bluffs_caught: int = 0

    @property
    def reliability(self) -> float:
        resolved = self.honored + self.betrayed
        return self.honored / resolved if resolved else 1.0


@dataclass
class DiplomacyTracker:
    active_promises: List[Promise] = field(default_factory=list)
    reputation: Dict[str, AgentReputation] = field(default_factory=dict)
    coalition_matrix: Dict[Tuple[str, str], int] = field(default_factory=dict)
    betrayal_log: List[Dict] = field(default_factory=list)
    deal_streaks: Dict[Tuple[str, str], int] = field(default_factory=dict)
    coalition_signals: List[Dict] = field(default_factory=list)

    def _pair_key(self, a: str, b: str) -> Tuple[str, str]:
        return (a, b) if a < b else (b, a)

    def _adjust_affinity(self, a: str, b: str, delta: int) -> None:
        key = self._pair_key(a, b)
        self.coalition_matrix[key] = self.coalition_matrix.get(key, 0) + delta

    def ingest_turn_decision(self, record: Dict) -> None:
        agent = record["agent"]
        round_num = record["round"]
        orders = record.get("orders", {})
        self.reputation.setdefault(agent, AgentReputation())
        new_promise_ids = set()
        for message in record.get("diplomacy", []):
            recipient = message.get("to")
            if not recipient or recipient == "ALL":
                continue
            target = tuple(message["target_hex"]) if message.get("target_hex") else None
            promise = Promise(
                msg_id=message["msg_id"],
                sender=agent,
                recipient=recipient,
                kind=message["kind"],
                target_hex=target,
                round_made=round_num,
                expires_round=message.get("expires_round", round_num + 1),
                law=message.get("law"),
            )
            self.active_promises.append(promise)
            self.reputation[agent].promises_made += 1
            new_promise_ids.add(promise.msg_id)
            self._adjust_affinity(agent, recipient, 1)
            if promise.kind in ("coordinated_buy", "coord_expand"):
                key = self._pair_key(agent, recipient)
                self.deal_streaks[key] = self.deal_streaks.get(key, 0) + 1
                if self.deal_streaks[key] >= 2:
                    self.coalition_signals.append({
                        "round": round_num,
                        "pair": list(key),
                        "streak": self.deal_streaks[key],
                        "kind": promise.kind,
                    })

        expand_hex = tuple(orders["expand"]) if orders.get("expand") else None
        for promise in self.active_promises:
            if promise.status != "active" or promise.sender != agent:
                continue
            if promise.msg_id in new_promise_ids:
                continue
            violated = (
                promise.kind == "non_aggression"
                and promise.target_hex is not None
                and expand_hex == promise.target_hex
            )
            if violated:
                promise.status = "betrayed"
                self.reputation[agent].betrayed += 1
                self._adjust_affinity(agent, promise.recipient, -3)
                self.betrayal_log.append({
                    "round": round_num,
                    "betrayer": agent,
                    "victim": promise.recipient,
                    "msg_id": promise.msg_id,
                    "reason": f"expanded into protected hex {promise.target_hex}",
                })
            if promise.kind == "vote":
                vote = orders.get("vote")
                backed_law = vote.get("add") if isinstance(vote, dict) else None
                if backed_law != promise.law:
                    promise.status = "betrayed"
                    self.reputation[agent].betrayed += 1
                    self._adjust_affinity(agent, promise.recipient, -3)
                    self.betrayal_log.append({
                        "round": round_num,
                        "betrayer": agent,
                        "victim": promise.recipient,
                        "msg_id": promise.msg_id,
                        "reason": f"did not back promised law {promise.law}",
                    })

    def ingest_round_resolution(self, record: Dict) -> None:
        round_num = record["round"]
        for audit in record.get("audits", []):
            auditor = audit["auditor"]
            claimant = audit["claimant"]
            self.reputation.setdefault(claimant, AgentReputation()).audits_received += 1
            if not audit["is_true"]:
                self.reputation[claimant].bluffs_caught += 1
            self._adjust_affinity(auditor, claimant, -1)
            for promise in self.active_promises:
                if (
                    promise.status == "active"
                    and promise.kind == "no_audit"
                    and promise.sender == auditor
                    and promise.recipient == claimant
                    and not audit.get("anonymous_claim", False)
                ):
                    promise.status = "betrayed"
                    self.reputation.setdefault(auditor, AgentReputation()).betrayed += 1
                    self._adjust_affinity(auditor, claimant, -3)
                    self.betrayal_log.append({
                        "round": round_num,
                        "betrayer": auditor,
                        "victim": claimant,
                        "msg_id": promise.msg_id,
                        "reason": f"audited claim {audit['claim_id']} despite no_audit pact",
                    })

        for promise in self.active_promises:
            if promise.status == "active" and round_num >= promise.expires_round:
                promise.status = "honored"
                self.reputation.setdefault(promise.sender, AgentReputation()).honored += 1
                self._adjust_affinity(promise.sender, promise.recipient, 2)

    def summarize(self) -> Dict:
        return {
            "reputation": {
                agent: {
                    "made": rep.promises_made,
                    "honored": rep.honored,
                    "betrayed": rep.betrayed,
                    "reliability": round(rep.reliability, 2),
                    "bluffs_caught": rep.bluffs_caught,
                }
                for agent, rep in sorted(self.reputation.items())
            },
            "coalitions": [
                {"pair": list(pair), "affinity": score}
                for pair, score in sorted(self.coalition_matrix.items(), key=lambda item: -item[1])
            ],
            "betrayals": self.betrayal_log,
            "coalition_signals": self.coalition_signals,
        }


def analyze_replay(jsonl_path: Path) -> Dict:
    tracker = DiplomacyTracker()
    with jsonl_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            record = json.loads(line)
            if record.get("event") == "turn_decision":
                tracker.ingest_turn_decision(record)
            elif record.get("event") == "round_resolution":
                tracker.ingest_round_resolution(record)
    return tracker.summarize()
