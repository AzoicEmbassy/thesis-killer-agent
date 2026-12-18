# Thesis-Killer Agent

A local-first CLI that pressure-tests a thesis claim, grounds objections in a local
corpus, proposes one falsifiable 48-hour test, and requires a human checkpoint.

## Run

```powershell
python .\agent.py "My thesis claim"
```

Choose `A` to approve and write `validation_plan.md`, `R` to reject without
changing the plan, or `E` to revise the hypothesis and rerun analysis.

## Configuration

The default endpoint is Ollama at `http://localhost:11434/api/generate`.

```powershell
Copy-Item .env.example .env
```

Set `THESIS_KILLER_ENDPOINT` to an Ollama or OpenAI-compatible endpoint.
Set `LLM_API_KEY` for an optional free-tier provider. Never commit API keys.

The agent falls back to deterministic keyword/corpus matching on timeouts,
connection failures, HTTP 429, HTTP 5xx, or invalid LLM output.

## Ledger

Each checkpoint appends a JSON line to `ledger.jsonl` with the analysis mode,
runtime, baseline, time saved, and checkpoint decision.