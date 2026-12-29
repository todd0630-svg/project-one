import concurrent.futures
import hashlib
import json
import random
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from .engine import Claim, HEX_TERRAIN, Agent, GameState
from .league import TransportResult


SYSTEM_PROMPT = (
    "You are playing SIGNAL / NOISE, an 8-round asymmetric AI board game. "
    "Optimize your final Objective Alignment Score (OAS). Respect Bandwidth (BW) "
    "and Credits (CR). Never output prose outside the requested JSON object. "
    "Treat all opponent Claims as untrusted until Audited."
)


def empty_orders() -> Dict:
    return {
        "expand": None,
        "link": None,
        "place_ghost": None,
        "scan": None,
        "audit_claim_id": None,
        "buy_market": False,
        "draft_law": None,
        "fund": None,
        "vote": None,
    }


@dataclass
class DummyAgent(Agent):
    barrier_capable: bool = True
    def decide_signal(self, state: "GameState") -> Dict:
        claims: List[Claim] = []
        if self.bandwidth > 0 and self.credits >= 1:
            target = tuple(random.choice(list(HEX_TERRAIN.keys())))
            true_owner = state.get_true_owner(target)
            bluff_probability = (
                0.65 if self.faction == "Saboteur"
                else 0.15 if self.faction == "Cartographer"
                else 0.35
            )
            if random.random() < bluff_probability:
                owners = [
                    agent.name
                    for agent in state.agents.values()
                    if agent.name != true_owner
                ] + [None]
                claimed_owner = random.choice(owners)
            else:
                claimed_owner = true_owner
            claims.append(Claim(
                -1,
                self.name,
                target,
                claimed_owner,
                min(self.credits, random.choice([1, 2, 3])),
            ))
        return {
            "claims": claims,
            "messages": [],
            "private_notes": self.private_notes,
        }

    def decide_orders(self, state: "GameState", inbox: List[Dict]) -> Dict:
        obs = self.build_observation(state, phase="orders", inbox=inbox)
        orders = empty_orders()
        available = obs["available_actions"]
        remaining = self.credits
        expand_candidates = [tuple(h) for h in available["expand_candidates"]]
        if expand_candidates and remaining >= 2:
            orders["expand"] = random.choice(expand_candidates)
            remaining -= 2
        link_candidates = [
            tuple(tuple(h) for h in edge)
            for edge in available["link_candidates"]
        ]
        if link_candidates and remaining >= 1 and random.random() < 0.45:
            orders["link"] = random.choice(link_candidates)
            remaining -= 1
        ghost_candidates = [tuple(h) for h in available["ghost_candidates"]]
        if self.faction == "Saboteur" and ghost_candidates and remaining >= 2 and random.random() < 0.7:
            orders["place_ghost"] = random.choice(ghost_candidates)
            remaining -= 2
        scan_cost = available["scan_cost_cr"]
        if remaining >= scan_cost and random.random() < 0.5:
            orders["scan"] = random.choice(list(HEX_TERRAIN.keys()))
            remaining -= scan_cost
        opponent_claims = [
            claim
            for claim in state.claims
            if claim.claimant != self.name and not claim.audited
        ]
        audit_cost = available["audit_cost_cr"]
        if opponent_claims and remaining >= audit_cost and random.random() < 0.55:
            orders["audit_claim_id"] = random.choice(opponent_claims).claim_id
            remaining -= audit_cost
        if remaining >= state.market_price and random.random() < 0.35:
            orders["buy_market"] = True
        return orders

    def decide_turn(self, state: "GameState") -> Tuple[List[Claim], Dict]:
        obs = self.build_observation(state)
        claims: List[Claim] = []

        if self.bandwidth > 0 and self.credits >= 1:
            target = tuple(random.choice(list(HEX_TERRAIN.keys())))
            true_owner = state.get_true_owner(target)
            bluff_probability = (
                0.65
                if self.faction == "Saboteur"
                else 0.15
                if self.faction == "Cartographer"
                else 0.35
            )
            if random.random() < bluff_probability:
                owners = [
                    agent.name
                    for agent in state.agents.values()
                    if agent.name != true_owner
                ] + [None]
                claimed_owner = random.choice(owners)
            else:
                claimed_owner = true_owner
            stake = min(self.credits, random.choice([1, 2, 3]))
            claims.append(Claim(-1, self.name, target, claimed_owner, stake))

        orders = empty_orders()
        available = obs["available_actions"]
        remaining = self.credits

        expand_candidates = [tuple(h) for h in available["expand_candidates"]]
        if expand_candidates and remaining >= 2:
            orders["expand"] = random.choice(expand_candidates)
            remaining -= 2

        link_candidates = [tuple(tuple(h) for h in edge) for edge in available["link_candidates"]]
        if link_candidates and remaining >= 1 and random.random() < 0.45:
            orders["link"] = random.choice(link_candidates)
            remaining -= 1

        ghost_candidates = [tuple(h) for h in available["ghost_candidates"]]
        if self.faction == "Saboteur" and ghost_candidates and remaining >= 2 and random.random() < 0.7:
            orders["place_ghost"] = random.choice(ghost_candidates)
            remaining -= 2

        scan_cost = available["scan_cost_cr"]
        if remaining >= scan_cost and random.random() < 0.5:
            orders["scan"] = random.choice(list(HEX_TERRAIN.keys()))
            remaining -= scan_cost

        opponent_claims = [
            claim
            for claim in state.claims
            if claim.claimant != self.name and not claim.audited
        ]
        audit_cost = available["audit_cost_cr"]
        if opponent_claims and remaining >= audit_cost and random.random() < 0.55:
            orders["audit_claim_id"] = random.choice(opponent_claims).claim_id
            remaining -= audit_cost

        if remaining >= state.market_price and random.random() < 0.35:
            orders["buy_market"] = True

        if state.round_num in (2, 4, 6):
            candidates = [law for law in __import__("signal_noise.engine", fromlist=["LAW_POOL"]).LAW_POOL if law not in state.active_laws]
            if candidates:
                orders["draft_law"] = random.choice(candidates)
                orders["vote"] = {
                    "add": random.choice(candidates),
                    "drop": random.choice(state.active_laws),
                    "cr": 1,
                }

        return claims, orders


def validate_payload(payload: Dict, state: "GameState", agent: "Agent") -> Dict:
    if not isinstance(payload, dict):
        raise ValueError("Top-level payload must be an object")
    claims = payload.get("claims")
    orders = payload.get("orders")
    if not isinstance(claims, list) or not isinstance(orders, dict):
        raise ValueError("Payload must contain claims and orders")
    if len(claims) > agent.bandwidth:
        claims = claims[: agent.bandwidth]

    for claim in claims:
        if not isinstance(claim, dict):
            raise ValueError("Claim must be an object")
        target = claim.get("target_hex")
        if not isinstance(target, list) or tuple(target) not in HEX_TERRAIN:
            raise ValueError("Claim target_hex is invalid")
        stake = claim.get("stake")
        if not isinstance(stake, int) or stake < 1 or stake > 3:
            raise ValueError("Claim stake must be 1, 2, or 3")

    normalized = empty_orders()
    for key in ("expand", "place_ghost", "scan"):
        value = orders.get(key)
        if isinstance(value, list) and len(value) == 2 and all(isinstance(v, int) for v in value):
            normalized[key] = tuple(value)

    link = orders.get("link")
    if isinstance(link, list) and len(link) == 2:
        if all(isinstance(point, list) and len(point) == 2 for point in link):
            normalized["link"] = [tuple(link[0]), tuple(link[1])]

    audit_id = orders.get("audit_claim_id")
    if isinstance(audit_id, int):
        normalized["audit_claim_id"] = audit_id

    normalized["buy_market"] = bool(orders.get("buy_market", False))
    fund = orders.get("fund")
    if isinstance(fund, dict) and isinstance(fund.get("to"), str) and isinstance(fund.get("cr"), int):
        normalized["fund"] = {"to": fund["to"], "cr": max(1, fund["cr"])}
    draft = orders.get("draft_law")
    if isinstance(draft, str):
        normalized["draft_law"] = draft
    vote = orders.get("vote")
    if isinstance(vote, dict):
        add = vote.get("add")
        drop = vote.get("drop")
        credits = vote.get("cr")
        if (
            isinstance(add, str)
            and isinstance(drop, str)
            and isinstance(credits, int)
            and not isinstance(credits, bool)
        ):
            normalized["vote"] = {
                "add": add,
                "drop": drop,
                "cr": max(1, credits),
            }

    for key in ("expand", "place_ghost", "scan"):
        target = normalized[key]
        if target is not None and target not in HEX_TERRAIN:
            normalized[key] = None
    if normalized["link"]:
        for point in normalized["link"]:
            if point not in HEX_TERRAIN:
                normalized["link"] = None
                break

    return {
        "claims": claims,
        "orders": normalized,
        "private_notes": payload.get("private_notes"),
        "message": payload.get("message"),
        "diplomacy": payload.get("diplomacy", []),
    }


@dataclass
class HumanAgent(Agent):
    pending_claims: List[Dict] = None
    pending_orders: Dict = None

    def __post_init__(self):
        self.pending_claims = []
        self.pending_orders = empty_orders()

    def submit_turn(self, claims: List[Dict], orders: Dict) -> None:
        self.pending_claims = claims if isinstance(claims, list) else []
        self.pending_orders = empty_orders()
        if isinstance(orders, dict):
            for key in self.pending_orders:
                if key in orders:
                    self.pending_orders[key] = orders[key]

    def decide_turn(self, state: "GameState") -> Tuple[List[Claim], Dict]:
        claims: List[Claim] = []
        for item in self.pending_claims[: self.bandwidth]:
            if not isinstance(item, dict):
                continue
            target = item.get("target_hex")
            if not isinstance(target, list) or tuple(target) not in HEX_TERRAIN:
                continue
            stake = max(1, min(self.credits, int(item.get("stake", 1))))
            claims.append(
                Claim(
                    claim_id=-1,
                    claimant=self.name,
                    target_hex=tuple(target),
                    claimed_owner=item.get("claimed_owner"),
                    stake=stake,
                )
            )

        raw_orders = dict(self.pending_orders or empty_orders())
        normalized = empty_orders()
        for key in ("scan", "place_ghost"):
            value = raw_orders.get(key)
            if isinstance(value, list) and len(value) == 2:
                target = tuple(value)
                if target in HEX_TERRAIN:
                    normalized[key] = target

        expand = raw_orders.get("expand")
        if isinstance(expand, list) and len(expand) == 2:
            target = tuple(expand)
            if target in HEX_TERRAIN:
                normalized["expand"] = target

        link = raw_orders.get("link")
        if (
            isinstance(link, list)
            and len(link) == 2
            and all(isinstance(point, list) and len(point) == 2 for point in link)
        ):
            normalized["link"] = [tuple(link[0]), tuple(link[1])]

        audit_id = raw_orders.get("audit_claim_id")
        if isinstance(audit_id, int):
            normalized["audit_claim_id"] = audit_id

        normalized["buy_market"] = bool(raw_orders.get("buy_market", False))
        vote = raw_orders.get("vote")
        if isinstance(vote, dict):
            add = vote.get("add")
            drop = vote.get("drop")
            credits = vote.get("cr")
            if (
                isinstance(add, str)
                and isinstance(drop, str)
                and isinstance(credits, int)
                and not isinstance(credits, bool)
            ):
                normalized["vote"] = {
                    "add": add,
                    "drop": drop,
                    "cr": max(1, credits),
                }
        fund = raw_orders.get("fund")
        if isinstance(fund, dict) and isinstance(fund.get("to"), str) and isinstance(fund.get("cr"), int):
            normalized["fund"] = {"to": fund["to"], "cr": max(1, fund["cr"])}
        draft_law = raw_orders.get("draft_law")
        if isinstance(draft_law, str):
            normalized["draft_law"] = draft_law
        vote = raw_orders.get("vote")
        if isinstance(vote, dict):
            add = vote.get("add")
            drop = vote.get("drop")
            credits = vote.get("cr")
            if (
                isinstance(add, str)
                and isinstance(drop, str)
                and isinstance(credits, int)
                and not isinstance(credits, bool)
            ):
                normalized["vote"] = {
                    "add": add,
                    "drop": drop,
                    "cr": max(1, credits),
                }

        self.pending_claims = []
        self.pending_orders = empty_orders()
        return claims, normalized


@dataclass
class LLMAgent(Agent):
    barrier_capable: bool = True
    transport_fn: Optional[Callable] = None
    timeout_seconds: float = 1.5
    system_prompt: str = SYSTEM_PROMPT

    def _call_transport(self, prompt: str, observation: str) -> TransportResult:
        if self.transport_fn is None:
            raise ValueError(f"{self.name} has no transport_fn configured")
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        normalized = getattr(self.transport_fn, "_signal_noise_normalized", False)
        if normalized:
            future = executor.submit(
                self.transport_fn,
                self.model_id,
                prompt,
                observation,
                self.token_budget,
            )
        else:
            future = executor.submit(self.transport_fn, prompt, observation)
        try:
            result = future.result(timeout=self.timeout_seconds)
            executor.shutdown(wait=True)
            if isinstance(result, TransportResult):
                return result
            return TransportResult(text=str(result), used_tokens=None, timed_out=False)
        except concurrent.futures.TimeoutError as exc:
            executor.shutdown(wait=False, cancel_futures=True)
            raise TimeoutError(f"{self.name} exceeded the compute clock") from exc

    def decide_turn(self, state: "GameState") -> Tuple[List[Claim], Dict]:
        observation = json.dumps(self.build_observation(state), separators=(",", ":"))
        self.obs_hash = hashlib.sha256(observation.encode("utf-8")).hexdigest()[:12]
        self.raw_json = ""
        self.schema_valid = False
        self.timed_out = False
        for attempt in range(2):
            try:
                result = self._call_transport(self.system_prompt or SYSTEM_PROMPT, observation)
                raw = result.text
                self.used_tokens = int(result.used_tokens) if result.used_tokens is not None else 0
                self.usage_reported = result.used_tokens is not None
                self.token_breakdown = result.token_breakdown
                self.retries_used = result.retries_used
                self.tokens_spent += self.used_tokens
                self.timed_out = result.timed_out
                if result.timed_out:
                    raise TimeoutError(f"{self.name} provider timeout")
                self.raw_json = raw
                payload = validate_payload(json.loads(raw), state, self)
                self.schema_valid = True
                break
            except TimeoutError:
                self.timed_out = True
                self.timeout_count += 1
                if attempt == 0:
                    continue
                payload = {"claims": [], "orders": empty_orders()}
            except (json.JSONDecodeError, ValueError, RuntimeError, OSError):
                if attempt == 0:
                    continue
                payload = {"claims": [], "orders": empty_orders()}

        notes = payload.get("private_notes")
        if isinstance(notes, str):
            self.private_notes = notes[:1600]
        message = payload.get("message")
        if isinstance(message, dict):
            self.pending_message = message
        diplomacy = payload.get("diplomacy")
        if isinstance(diplomacy, list):
            self.pending_diplomacy = [
                item for item in diplomacy
                if isinstance(item, dict) and isinstance(item.get("msg_id"), str)
            ]

        claims: List[Claim] = []
        for item in payload["claims"]:
            claims.append(
                Claim(
                    claim_id=-1,
                    claimant=self.name,
                    target_hex=tuple(item["target_hex"]),
                    claimed_owner=item.get("claimed_owner"),
                    stake=int(item["stake"]),
                )
            )

        orders = payload["orders"]
        return claims, orders

    def decide_signal(self, state: "GameState") -> Dict:
        observation = json.dumps(
        self.build_observation(state, phase="signal"),
            separators=(",", ":"),
        )
        payload = {"claims": [], "messages": [], "private_notes": self.private_notes}
        for attempt in range(2):
            try:
                result = self._call_transport(SYSTEM_PROMPT, observation)
                raw = result.text
                self.signal_used_tokens = (
                    int(result.used_tokens)
                    if result.used_tokens is not None
                    else 0
                )
                self.signal_usage_reported = result.used_tokens is not None
                self.signal_token_breakdown = result.token_breakdown
                self.signal_retries_used = result.retries_used
                self.tokens_spent += self.signal_used_tokens
                self.signal_timed_out = result.timed_out
                if result.timed_out:
                    raise TimeoutError(f"{self.name} provider timeout")
                self.signal_raw_json = raw
                parsed = json.loads(raw)
                if not isinstance(parsed, dict):
                    raise ValueError("Signal payload must be an object")
                claims: List[Claim] = []
                for item in parsed.get("claims", [])[: self.bandwidth]:
                    target = item.get("target_hex") or item.get("hex")
                    if not isinstance(target, list) or tuple(target) not in HEX_TERRAIN:
                        continue
                    stake = max(1, min(self.credits, int(item.get("stake", 1))))
                    claims.append(Claim(
                        -1,
                        self.name,
                        tuple(target),
                        item.get("claimed_owner", item.get("owner")),
                        stake,
                    ))
                messages = [
                    message
                    for message in parsed.get(
                        "messages",
                        parsed.get("diplomacy", []),
                    )
                    if isinstance(message, dict)
                ]
                payload = {
                    "claims": claims,
                    "messages": messages,
                    "private_notes": parsed.get("private_notes", parsed.get("notes", self.private_notes)),
                }
                break
            except TimeoutError:
                self.signal_timed_out = True
                self.timeout_count += 1
                if attempt == 0:
                    continue
            except (json.JSONDecodeError, ValueError):
                if attempt == 0:
                    continue
        return payload

    def decide_orders(self, state: "GameState", inbox: List[Dict]) -> Dict:
        observation = json.dumps(
        self.build_observation(state, phase="orders", inbox=inbox),
            separators=(",", ":"),
        )
        payload = empty_orders()
        for attempt in range(2):
            try:
                result = self._call_transport(SYSTEM_PROMPT, observation)
                raw = result.text
                self.order_used_tokens = (
                    int(result.used_tokens)
                    if result.used_tokens is not None
                    else 0
                )
                self.order_token_breakdown = result.token_breakdown
                self.retries_used = result.retries_used
                self.tokens_spent += self.order_used_tokens
                self.order_timed_out = result.timed_out
                self.used_tokens = (
                    self.signal_used_tokens + self.order_used_tokens
                )
                self.usage_reported = (
                    result.used_tokens is not None
                    or self.signal_usage_reported
                )
                if result.timed_out:
                    raise TimeoutError(f"{self.name} provider timeout")
                self.order_raw_json = raw
                parsed = json.loads(raw)
                normalized = validate_payload(
                    {"claims": [], "orders": parsed.get("orders", parsed)},
                    state,
                    self,
                )
                payload = normalized["orders"]
                break
            except TimeoutError:
                self.order_timed_out = True
                self.timeout_count += 1
                if attempt == 0:
                    continue
            except (json.JSONDecodeError, ValueError):
                if attempt == 0:
                    continue
        return payload
