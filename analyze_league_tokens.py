import csv
import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple


CSV_FIELDNAMES = [
    "model",
    "faction",
    "games",
    "mean_oas",
    "thought_share_pct",
    "retries",
    "oas_per_1k_tokens",
]


def _init_bucket() -> Dict[str, object]:
    return {
        "turns": 0,
        "usage_reported_turns": 0,
        "prompt_tokens": 0,
        "candidate_tokens": 0,
        "thought_tokens": 0,
        "total_tokens": 0,
        "retries": 0,
        "timeouts": 0,
        "oas_samples": [],
    }


def _safe_int(val: object) -> int:
    return int(val) if isinstance(val, (int, float)) and not isinstance(val, bool) else 0


def _pct(part: int, whole: int) -> float:
    return (part / whole * 100.0) if whole > 0 else 0.0


def _bucket_metrics(stats: Dict[str, object]) -> Dict[str, float]:
    samples: List[int] = stats["oas_samples"]
    prompt = _safe_int(stats["prompt_tokens"])
    candidate = _safe_int(stats["candidate_tokens"])
    thought = _safe_int(stats["thought_tokens"])
    total = _safe_int(stats["total_tokens"])
    retries = _safe_int(stats["retries"])

    denom = prompt + candidate + thought
    if denom == 0:
        denom = total
    total_k = total / 1000.0
    mean_oas = statistics.mean(samples) if samples else 0.0
    oas_per_1k = (
        sum(samples) / total_k
        if total_k > 0 and samples
        else 0.0
    )
    return {
        "games": float(len(samples)),
        "mean_oas": mean_oas,
        "thought_share_pct": _pct(thought, denom),
        "retries": float(retries),
        "oas_per_1k_tokens": oas_per_1k,
    }


def aggregate_jsonl_logs(
    log_paths: Iterable[Path],
) -> Tuple[
    Dict[Tuple[str], Dict[str, object]],
    Dict[Tuple[str, str], Dict[str, object]],
]:
    by_model: Dict[Tuple[str], Dict[str, object]] = defaultdict(_init_bucket)
    by_model_faction: Dict[Tuple[str, str], Dict[str, object]] = defaultdict(_init_bucket)

    for path in sorted(log_paths):
        seat_meta: Dict[Tuple[str, str], Tuple[str, str]] = {}
        pending_scores: List[Tuple[str, str, int]] = []

        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                record = json.loads(line)
                event = record.get("event")

                if event == "turn_decision":
                    game_id = str(record.get("game_id") or path.stem)
                    agent = str(record.get("agent") or "unknown")
                    model_id = str(record.get("model_id") or "unknown")
                    faction = str(record.get("faction") or "unknown")
                    seat_meta[(game_id, agent)] = (model_id, faction)

                    clock = record.get("clock") or {}
                    prompt = _safe_int(clock.get("prompt_token_count"))
                    candidate = _safe_int(clock.get("candidates_token_count"))
                    thought = _safe_int(clock.get("thoughts_token_count"))
                    retries = _safe_int(clock.get("retries_used"))
                    timed_out = 1 if clock.get("timed_out") else 0

                    reported_flag = clock.get("usage_reported")
                    has_usage = (
                        bool(reported_flag)
                        if reported_flag is not None
                        else any(
                            clock.get(key) is not None
                            for key in (
                                "used_tokens",
                                "prompt_token_count",
                                "candidates_token_count",
                                "thoughts_token_count",
                            )
                        )
                    )

                    explicit_total = clock.get("used_tokens")
                    total = (
                        _safe_int(explicit_total)
                        if explicit_total is not None
                        and _safe_int(explicit_total) > 0
                        else prompt + candidate + thought
                    )

                    for bucket in (
                        by_model[(model_id,)],
                        by_model_faction[(model_id, faction)],
                    ):
                        bucket["turns"] = _safe_int(bucket["turns"]) + 1
                        bucket["usage_reported_turns"] = (
                            _safe_int(bucket["usage_reported_turns"])
                            + int(has_usage)
                        )
                        bucket["prompt_tokens"] = (
                            _safe_int(bucket["prompt_tokens"]) + prompt
                        )
                        bucket["candidate_tokens"] = (
                            _safe_int(bucket["candidate_tokens"]) + candidate
                        )
                        bucket["thought_tokens"] = (
                            _safe_int(bucket["thought_tokens"]) + thought
                        )
                        bucket["total_tokens"] = (
                            _safe_int(bucket["total_tokens"]) + total
                        )
                        bucket["retries"] = (
                            _safe_int(bucket["retries"]) + retries
                        )
                        bucket["timeouts"] = (
                            _safe_int(bucket["timeouts"]) + timed_out
                        )

                elif event == "match_end":
                    game_id = str(record.get("game_id") or path.stem)
                    scoreboard = record.get("scoreboard")
                    if not scoreboard:
                        faction_scores = record.get("scores") or {}
                        scoreboard = {}
                        for (key_game_id, seat_name), meta in seat_meta.items():
                            if key_game_id != game_id or meta[0] == "unknown":
                                continue
                            faction = meta[1]
                            if faction in faction_scores:
                                scoreboard[seat_name] = {
                                    "model_id": meta[0],
                                    "faction": faction,
                                    "oas": faction_scores[faction],
                                }
                    for seat, entry in scoreboard.items():
                        if not isinstance(entry, dict):
                            continue
                        oas_value = entry.get("oas")
                        if oas_value is None:
                            continue
                        fallback = seat_meta.get(
                            (game_id, seat),
                            ("unknown", "unknown"),
                        )
                        model_id = str(entry.get("model_id") or fallback[0])
                        faction = str(entry.get("faction") or fallback[1])
                        pending_scores.append(
                            (model_id, faction, _safe_int(oas_value))
                        )

        for model_id, faction, oas_value in pending_scores:
            by_model[(model_id,)]["oas_samples"].append(oas_value)
            by_model_faction[(model_id, faction)]["oas_samples"].append(oas_value)

    return by_model, by_model_faction


def render_table(
    rows: Dict[Tuple[str, ...], Dict[str, object]],
    key_headers: Tuple[str, ...],
) -> str:
    headers = list(key_headers) + [
        "Games",
        "Mean OAS",
        "OAS/1k",
        "Usage%",
        "Prompt %",
        "Cand %",
        "Thought %",
        "Retries",
        "Ret/1k",
        "Timeouts",
    ]
    align = [":---"] * len(key_headers) + [
        "---:"
    ] * (len(headers) - len(key_headers))
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(align) + " |",
    ]

    def mean_oas(stats: Dict[str, object]) -> float:
        samples = stats["oas_samples"]
        return statistics.mean(samples) if samples else 0.0

    ordered = sorted(
        rows.items(),
        key=lambda item: (
            -mean_oas(item[1]),
            -_safe_int(item[1]["total_tokens"]),
            item[0],
        ),
    )

    for keys, stats in ordered:
        samples: List[int] = stats["oas_samples"]
        prompt = _safe_int(stats["prompt_tokens"])
        candidate = _safe_int(stats["candidate_tokens"])
        thought = _safe_int(stats["thought_tokens"])
        total = _safe_int(stats["total_tokens"])
        retries = _safe_int(stats["retries"])
        timeouts = _safe_int(stats["timeouts"])
        turns = _safe_int(stats["turns"])
        reported = _safe_int(stats["usage_reported_turns"])

        denom = prompt + candidate + thought
        if denom == 0:
            denom = total
        total_k = total / 1000.0
        oas_per_1k = (
            sum(samples) / total_k
            if total_k > 0 and samples
            else 0.0
        )
        retry_per_1k = retries / total_k if total_k > 0 else 0.0
        mean = statistics.mean(samples) if samples else 0.0

        cells = [f"`{key}`" for key in keys] + [
            str(len(samples)),
            f"{mean:.2f}",
            f"{oas_per_1k:.2f}",
            f"{_pct(reported, turns):.0f}%",
            f"{_pct(prompt, denom):.1f}%",
            f"{_pct(candidate, denom):.1f}%",
            f"{_pct(thought, denom):.1f}%",
            str(retries),
            f"{retry_per_1k:.2f}",
            str(timeouts),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def export_token_oas_csv(
    by_model: Dict[Tuple[str], Dict[str, object]],
    by_model_faction: Dict[Tuple[str, str], Dict[str, object]],
    out_csv: Path,
) -> None:
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDNAMES)
        writer.writeheader()

        for (model_id,), stats in sorted(by_model.items()):
            metrics = _bucket_metrics(stats)
            writer.writerow({
                "model": model_id,
                "faction": "",
                "games": int(metrics["games"]),
                "mean_oas": round(metrics["mean_oas"], 3),
                "thought_share_pct": round(metrics["thought_share_pct"], 2),
                "retries": int(metrics["retries"]),
                "oas_per_1k_tokens": round(metrics["oas_per_1k_tokens"], 3),
            })

        for (model_id, faction), stats in sorted(by_model_faction.items()):
            metrics = _bucket_metrics(stats)
            writer.writerow({
                "model": model_id,
                "faction": faction,
                "games": int(metrics["games"]),
                "mean_oas": round(metrics["mean_oas"], 3),
                "thought_share_pct": round(metrics["thought_share_pct"], 2),
                "retries": int(metrics["retries"]),
                "oas_per_1k_tokens": round(metrics["oas_per_1k_tokens"], 3),
            })


def main(
    league_dir: Path = Path("artifacts/league"),
    out_md: Optional[Path] = Path("artifacts/league/token_shares.md"),
    out_csv: Optional[Path] = Path("artifacts/league/token_oas_summary.csv"),
) -> None:
    jsonl_files = sorted(league_dir.glob("*.jsonl"))
    if not jsonl_files:
        print(f"No JSONL files found in {league_dir}")
        return

    by_model, by_model_faction = aggregate_jsonl_logs(jsonl_files)
    model_md = render_table(by_model, ("Model",))
    matrix_md = render_table(by_model_faction, ("Model", "Faction"))

    report = (
        f"# SIGNAL / NOISE Token Shares, 429 Retries & OAS "
        f"({len(jsonl_files)} files)\n\n"
        f"## By Model\n\n{model_md}\n\n"
        f"## By Model × Faction\n\n{matrix_md}\n"
    )
    if out_md is not None:
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(report, encoding="utf-8")
    if out_csv is not None:
        export_token_oas_csv(by_model, by_model_faction, out_csv)
    print(report)
    if out_csv is not None:
        print(f"Wrote CSV -> {out_csv}")


if __name__ == "__main__":
    main()
