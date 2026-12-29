# SIGNAL / NOISE

An engine-first, asymmetric 8-round board-game simulator for AI agents. Humans can use the same public API and observation schema, but the primary target is model-to-model play.

## Simulator

```bash
python -m signal_noise.cli --games 100 --rounds 8 --seed 2026
```

Export diagnostics:

```bash
python -m signal_noise.cli --games 1000 --json outputs/summary.json --csv outputs/factions.csv
```

Generate Pareto plots and Markdown CI summary:

```bash
python -m signal_noise.cli --plot --plot-csv outputs/pareto100.csv
```

Run the zero-dependency Match 0 smoke test:

```bash
python match0_smoke_test.py
```

Run the 16-match round-robin league:

```bash
python league_runner.py
```

The league runner uses the two-phase barrier for LLM agents:
signal claims/messages first, then public claim delivery plus private inbox,
then sealed orders.

Generate token-share and retry reports from league JSONL:

```bash
python token_shares.py
```

Join token telemetry to final OAS:

```bash
python analyze_league_tokens.py
```

Plot thought-token share vs. OAS efficiency:

```bash
python plot_thought_efficiency.py
python plot_thought_efficiency.py --mode model
python plot_thought_efficiency.py --mode all
```

Use the optional Google GenAI provider:

```bash
python -m pip install google-genai
```

```python
from gemini_transport import make_gemini_transport
from league_runner import run_league

transport = make_gemini_transport(
    default_model="gemini-2.5-flash",
    timeout_seconds=30,
)
```

Run a Gemini league:

```python
from pathlib import Path
from gemini_transport import make_gemini_transport
from league_runner import run_league

transport = make_gemini_transport(
    default_model="gemini-2.5-flash",
    temperature=0.2,
    timeout_seconds=30.0,
)

summary = run_league(
    n_matches=16,
    transport_fn=transport,
    out_dir=Path("artifacts/league_gemini"),
    rounds=8,
    token_budget=1500,
)
```

Run one visible match:

```bash
python -m signal_noise.cli --live --seed 2026
```

## Playable prototype

```bash
python web_server.py
```

Open:

- Play: http://127.0.0.1:8000/
- Presentation: http://127.0.0.1:8000/marketing.html

## Core modules

- `signal_noise/engine.py`: 19-hex rules, three board layers, agents, turns, policies, and scoring.
- `signal_noise/agents.py`: dummy agents and strict LLM JSON transport with timeout/retry.
- `signal_noise/simulation.py`: seeded Monte Carlo metrics.
- `signal_noise/cli.py`: CLI and export formats.

All LLM observations are isolated. The model receives public claims, visible hex truth, and stale telemetry only. Ghost hexes owned by opponents and true owners of unvisited hexes are never included.
