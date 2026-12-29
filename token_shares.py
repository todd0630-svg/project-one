import json
from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, Tuple


def _init_bucket() -> Dict[str, int]:
    return {
        "turns": 0,
        "usage_reported_turns": 0,
        "prompt_tokens": 0,
        "candidate_tokens": 0,
        "thought_tokens": 0,
        "total_tokens": 0,
        "retries": 0,
        "timeouts": 0,
    }


def _safe_int(val: object) -> int:
    return int(val) if isinstance(val, (int, float)) and not isinstance(val, bool) else 0


def aggregate_jsonl_logs(
    log_paths: Iterable[Path],
) -> Tuple[
    Dict[Tuple[str], Dict[str, int]],
    Dict[Tuple[str, str], Dict[str, int]],
]:
    by_model: Dict[Tuple[str], Dict[str, int]] = defaultdict(_init_bucket)
    by_model_faction: Dict[Tuple[str, str], Dict[str, int]] = defaultdict(_init_bucket)

    for path in sorted(log_paths):
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                if rec.get("event") != "turn_decision":
                    continue

                model_id = str(rec.get("model_id") or "unknown")
                faction = str(rec.get("faction") or "unknown")
                clock = rec.get("clock") or {}

                prompt = _safe_int(clock.get("prompt_token_count"))
                cand = _safe_int(clock.get("candidates_token_count"))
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
                if explicit_total is not None and _safe_int(explicit_total) > 0:
                    total = _safe_int(explicit_total)
                else:
                    total = prompt + cand + thought

                for bucket in (
                    by_model[(model_id,)],
                    by_model_faction[(model_id, faction)],
                ):
                    bucket["turns"] += 1
                    bucket["usage_reported_turns"] += int(has_usage)
                    bucket["prompt_tokens"] += prompt
                    bucket["candidate_tokens"] += cand
                    bucket["thought_tokens"] += thought
                    bucket["total_tokens"] += total
                    bucket["retries"] += retries
                    bucket["timeouts"] += timed_out

    return by_model, by_model_faction


def _pct(part: int, whole: int) -> float:
    return (part / whole * 100.0) if whole > 0 else 0.0


def render_table(
    rows: Dict[Tuple[str, ...], Dict[str, int]],
    key_headers: Tuple[str, ...],
    sort_by_total: bool = True,
) -> str:
    headers = list(key_headers) + [
        "Turns",
        "Usage%",
        "Prompt %",
        "Cand %",
        "Thought %",
        "Total Tok",
        "Retries",
        "Timeouts",
    ]
    align = [":---"] * len(key_headers) + [
        "---:"
    ] * (len(headers) - len(key_headers))
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(align) + " |",
    ]

    ordered = sorted(
        rows.items(),
        key=lambda item: (
            (-item[1]["total_tokens"], item[0])
            if sort_by_total
            else (item[0],)
        ),
    )
    for keys, stats in ordered:
        denom = (
            stats["prompt_tokens"]
            + stats["candidate_tokens"]
            + stats["thought_tokens"]
        )
        if denom == 0:
            denom = stats["total_tokens"]
        cells = [f"`{key}`" for key in keys] + [
            str(stats["turns"]),
            f"{_pct(stats['usage_reported_turns'], stats['turns']):.0f}%",
            f"{_pct(stats['prompt_tokens'], denom):.1f}%",
            f"{_pct(stats['candidate_tokens'], denom):.1f}%",
            f"{_pct(stats['thought_tokens'], denom):.1f}%",
            f"{stats['total_tokens']:,}",
            str(stats["retries"]),
            str(stats["timeouts"]),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main(
    league_dir: Path = Path("artifacts/league"),
    out_md: Path = Path("artifacts/league/token_shares.md"),
) -> None:
    jsonl_files = sorted(league_dir.glob("*.jsonl"))
    if not jsonl_files:
        print(f"No JSONL files found in {league_dir}")
        return

    by_model, by_model_faction = aggregate_jsonl_logs(jsonl_files)
    model_md = render_table(by_model, ("Model",))
    matrix_md = render_table(by_model_faction, ("Model", "Faction"))

    report = (
        f"# SIGNAL / NOISE Token Share & Retry Summary "
        f"({len(jsonl_files)} files)\n\n"
        f"## By Model\n\n{model_md}\n\n"
        f"## By Model × Faction\n\n{matrix_md}\n"
    )
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
