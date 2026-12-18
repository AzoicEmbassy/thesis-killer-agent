import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
SCHEMA_PATH = BASE_DIR / "schema.json"
CORPUS_PATH = BASE_DIR / "corpus.json"
LEDGER_PATH = BASE_DIR / "ledger.jsonl"
PLAN_PATH = BASE_DIR / "validation_plan.md"
DEFAULT_ENDPOINT = "http://localhost:11434/api/generate"

SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Thesis Killer Analysis",
    "type": "object",
    "additionalProperties": False,
    "required": ["claim", "objections", "experiment_48h", "human_checkpoint"],
    "properties": {
        "claim": {"type": "string", "minLength": 1},
        "objections": {
            "type": "array",
            "minItems": 3,
            "maxItems": 3,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["title", "reason", "source_ref", "verified"],
                "properties": {
                    "title": {"type": "string", "minLength": 1},
                    "reason": {"type": "string", "minLength": 1},
                    "source_ref": {"type": "string", "minLength": 1},
                    "verified": {"type": "boolean"},
                },
            },
        },
        "experiment_48h": {"type": "string", "minLength": 1},
        "human_checkpoint": {
            "type": "string",
            "enum": ["pending", "approved", "rejected", "edited"],
        },
    },
}

STARTER_CORPUS = [
    {
        "id": "C001",
        "title": "Statistical significance versus practical significance",
        "claim": "A statistically significant result does not necessarily imply a meaningful or practically important effect.",
        "keywords": ["statistical", "significance", "sample", "effect", "p-value", "power"],
        "source_ref": "C001: Statistical versus practical significance",
        "summary": "Hypothesis tests can detect small effects in large samples even when the effect is not practically relevant.",
    },
    {
        "id": "C002",
        "title": "Correlation is not causation",
        "claim": "An observed association can be caused by confounding, reverse causality, or selection bias.",
        "keywords": ["correlation", "caus", "association", "confound", "bias", "observational"],
        "source_ref": "C002: Correlation versus causation",
        "summary": "A relationship between variables does not establish that one variable causes another.",
    },
    {
        "id": "C003",
        "title": "External validity and generalization",
        "claim": "Results from a narrow sample or setting may not transfer to a broader population.",
        "keywords": ["general", "population", "sample", "context", "setting", "transfer", "external"],
        "source_ref": "C003: External validity",
        "summary": "Study populations and settings constrain how broadly findings can be applied.",
    },
    {
        "id": "C004",
        "title": "Measurement validity",
        "claim": "A measure may be unreliable or may not measure the construct it is intended to represent.",
        "keywords": ["measure", "measurement", "survey", "metric", "valid", "reliab", "construct"],
        "source_ref": "C004: Measurement validity",
        "summary": "Instrument quality and construct validity can undermine interpretation.",
    },
    {
        "id": "C005",
        "title": "Selection bias",
        "claim": "The people or records in a dataset may differ systematically from the population of interest.",
        "keywords": ["selection", "sample", "missing", "dropout", "represent", "dataset", "particip"],
        "source_ref": "C005: Selection bias",
        "summary": "Non-random inclusion or missingness can make estimates systematically different.",
    },
    {
        "id": "C006",
        "title": "Reproducibility and replication",
        "claim": "One result can fail to reproduce under a new sample, implementation, or analysis.",
        "keywords": ["reproduc", "replic", "robust", "method", "implementation", "sensitivity"],
        "source_ref": "C006: Reproducibility",
        "summary": "A finding should be checked against alternative specifications and independent samples.",
    },
]


def read_json(path, default):
    try:
        if path.exists():
            text = path.read_text(encoding="utf-8").strip()
            if text:
                return json.loads(text)
    except (json.JSONDecodeError, OSError) as exc:
        print(f"Warning: could not read {path.name}: {exc}", file=sys.stderr)
    return default


def load_dotenv():
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            if key and key not in os.environ:
                os.environ[key] = value
    except OSError as exc:
        print(f"Warning: could not read .env: {exc}", file=sys.stderr)


def ensure_schema():
    if not SCHEMA_PATH.exists() or not SCHEMA_PATH.read_text(encoding="utf-8").strip():
        SCHEMA_PATH.write_text(json.dumps(SCHEMA, indent=2) + "\n", encoding="utf-8")


def ensure_corpus():
    corpus = read_json(CORPUS_PATH, None)
    if not isinstance(corpus, dict) or not isinstance(corpus.get("entries"), list):
        corpus = {"entries": STARTER_CORPUS}
        CORPUS_PATH.write_text(json.dumps(corpus, indent=2) + "\n", encoding="utf-8")
    return corpus


def corpus_entries(corpus):
    entries = corpus.get("entries", []) if isinstance(corpus, dict) else []
    return [entry for entry in entries if isinstance(entry, dict)]


def score_entry(claim, entry):
    haystack = " ".join(
        str(entry.get(field, "")) for field in ("title", "claim", "keywords", "summary")
    ).lower()
    claim_terms = {
        term.strip(".,!?;:()[]{}").lower()
        for term in claim.lower().split()
        if len(term.strip(".,!?;:()[]{}")) >= 4
    }
    return sum(1 for term in claim_terms if term in haystack)


def fallback_analysis(claim, entries):
    ranked = sorted(entries, key=lambda entry: (-score_entry(claim, entry), str(entry.get("id", ""))))
    selected = ranked[:3]
    if len(selected) < 3:
        selected = selected + [entry for entry in STARTER_CORPUS if entry not in selected][:3 - len(selected)]

    objections = []
    for index, entry in enumerate(selected[:3]):
        source_ref = str(entry.get("source_ref") or entry.get("id") or "unverified")
        title = str(entry.get("title") or f"Unverified objection {index + 1}")
        reason = str(entry.get("summary") or entry.get("claim") or "The claim is not yet supported by the local corpus.")
        is_match = score_entry(claim, entry) > 0
        objections.append({
            "title": title,
            "reason": reason,
            "source_ref": source_ref if is_match else "unverified",
            "verified": bool(is_match),
        })

    return {
        "claim": claim,
        "objections": objections,
        "experiment_48h": "Within 48 hours, recruit or select a defined sample, pre-register one primary outcome, run the smallest disconfirming test for this claim, and compare the result against a decision rule specified before data collection.",
        "human_checkpoint": "pending",
    }


def extract_json_object(text):
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines:
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            parsed = json.loads(text[start:end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            return None
    return None


def build_prompt(claim, entries):
    return (
        "You are a critical thesis reviewer. Return exactly one JSON object and no markdown. "
        "Use only the local corpus for source_ref values. "
        "An unsupported objection must use source_ref \"unverified\" and verified false. "
        "Do not invent citations or evidence.\n\n"
        f"Claim: {claim}\n\n"
        f"Local corpus: {json.dumps(entries, ensure_ascii=False)}\n\n"
        "Required JSON shape: "
        '{"claim":"<string>","objections":[{"title":"<string>","reason":"<string>",'
        '"source_ref":"<source_ref or unverified>","verified":true_or_false}],'
        '"experiment_48h":"<one falsifiable 48-hour test>",'
        '"human_checkpoint":"pending"}\n'
        "The objections array must contain exactly 3 items."
    )


def call_llm(prompt):
    endpoint = os.getenv("THESIS_KILLER_ENDPOINT") or os.getenv("FREE_TIER_ENDPOINT") or DEFAULT_ENDPOINT
    model = os.getenv("OLLAMA_MODEL") or "llama3.2"
    timeout = float(os.getenv("LLM_TIMEOUT_SECONDS", "8"))
    if "/api/generate" in endpoint:
        payload = {"model": model, "prompt": prompt, "stream": False}
    else:
        payload = {
            "model": os.getenv("LLM_MODEL") or model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
        }

    data = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    api_key = os.getenv("LLM_API_KEY") or os.getenv("FREE_TIER_API_KEY")
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(endpoint, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"LLM HTTP error {exc.code}: {exc.reason}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"LLM connection error: {exc}") from exc

    envelope = json.loads(raw)
    if isinstance(envelope, dict) and isinstance(envelope.get("response"), str):
        return envelope["response"]
    choices = envelope.get("choices") if isinstance(envelope, dict) else None
    if isinstance(choices, list) and choices:
        message = choices[0].get("message", {})
        if isinstance(message, dict) and isinstance(message.get("content"), str):
            return message["content"]
    if isinstance(envelope, dict) and isinstance(envelope.get("text"), str):
        return envelope["text"]
    raise RuntimeError("LLM returned an unexpected response format")


def normalize_analysis(raw, claim, entries):
    if not isinstance(raw, dict):
        return None
    objections = raw.get("objections")
    if not isinstance(objections, list) or len(objections) != 3:
        return None

    valid_refs = set()
    for entry in entries:
        for field in ("id", "source_ref"):
            value = entry.get(field)
            if isinstance(value, str) and value.strip():
                valid_refs.add(value.strip())

    normalized = []
    for item in objections:
        if not isinstance(item, dict):
            return None
        title = str(item.get("title") or "").strip()
        reason = str(item.get("reason") or "").strip()
        source_ref = str(item.get("source_ref") or "").strip()
        verified = item.get("verified") is True
        if not title or not reason:
            return None
        if source_ref not in valid_refs:
            source_ref = "unverified"
            verified = False
        normalized.append({
            "title": title,
            "reason": reason,
            "source_ref": source_ref,
            "verified": verified,
        })

    experiment = str(raw.get("experiment_48h") or "").strip()
    if not experiment:
        return None
    return {
        "claim": str(claim).strip(),
        "objections": normalized,
        "experiment_48h": experiment,
        "human_checkpoint": "pending",
    }


def analyze_claim(claim, entries):
    try:
        text = call_llm(build_prompt(claim, entries))
        analysis = normalize_analysis(extract_json_object(text), claim, entries)
        if analysis is not None:
            return analysis, "llm"
    except (RuntimeError, json.JSONDecodeError, urllib.error.URLError, TimeoutError) as exc:
        print(f"LLM unavailable ({exc}); using deterministic corpus fallback.", file=sys.stderr)
    except Exception as exc:
        print(f"LLM failed ({exc}); using deterministic corpus fallback.", file=sys.stderr)
    return fallback_analysis(claim, entries), "fallback"


def print_objections(analysis):
    print("\nObjections:")
    for index, objection in enumerate(analysis["objections"], 1):
        status = "verified" if objection["verified"] else "unverified"
        print(f"{index}. {objection['title']} [{status}]")
        print(f"   Reason: {objection['reason']}")
        print(f"   Source: {objection['source_ref']}")


def append_ledger(mode, started_at, decision, baseline_minutes):
    elapsed = time.monotonic() - started_at
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "mode": mode,
        "baseline_minutes": baseline_minutes,
        "runtime_seconds": round(elapsed, 3),
        "net_minutes_saved": round(max(0.0, baseline_minutes - elapsed / 60.0), 3),
        "checkpoint_decision": decision,
    }
    with LEDGER_PATH.open("a", encoding="utf-8") as ledger:
        ledger.write(json.dumps(record, ensure_ascii=False) + "\n")


def write_validation_plan(analysis):
    lines = ["# 48-Hour Validation Plan", "", f"**Claim:** {analysis['claim']}", "", "## Objections", ""]
    for index, objection in enumerate(analysis["objections"], 1):
        status = "verified" if objection["verified"] else "unverified"
        lines.extend([
            f"{index}. **{objection['title']}** ({status})",
            f"   - {objection['reason']}",
            f"   - Source: `{objection['source_ref']}`",
            "",
        ])
    lines.extend([
        "## Falsifiable 48-Hour Test",
        "",
        analysis["experiment_48h"],
        "",
        "## Human Checkpoint",
        "",
        "approved",
        "",
    ])
    PLAN_PATH.write_text("\n".join(lines), encoding="utf-8")


def checkpoint_loop(initial_claim, entries, baseline_minutes):
    claim = initial_claim
    while True:
        started_at = time.monotonic()
        analysis, mode = analyze_claim(claim, entries)
        print(f"\nAnalysis mode: {mode}")
        print(f"Claim: {analysis['claim']}")
        print_objections(analysis)

        while True:
            choice = input("\n[A]pprove, [R]eject, or [E]dit hypothesis: ").strip().lower()
            if choice in ("a", "approve", "approved"):
                decision = "approved"
                break
            if choice in ("r", "reject", "rejected"):
                decision = "rejected"
                break
            if choice in ("e", "edit"):
                decision = "edited"
                break
            print("Please enter A, R, or E.")

        append_ledger(mode, started_at, decision, baseline_minutes)
        if decision == "approved":
            write_validation_plan(analysis)
            print(f"\nApproved. Wrote validation plan to {PLAN_PATH.name}.")
            return
        if decision == "rejected":
            print("\nRejected. validation_plan.md was not written or changed.")
            return

        revised = input("Enter revised hypothesis: ").strip()
        if not revised:
            print("A revised hypothesis cannot be empty.")
            continue
        print("\nRunning analysis again with the revised hypothesis...")
        claim = revised


def parse_args():
    parser = argparse.ArgumentParser(description="Find objections and a 48-hour test for a thesis claim.")
    parser.add_argument("claim", nargs="*", help="The thesis claim to test.")
    return parser.parse_args()


def main():
    load_dotenv()
    ensure_schema()
    corpus = ensure_corpus()
    entries = corpus_entries(corpus)

    args = parse_args()
    claim = " ".join(args.claim).strip()
    if not claim:
        claim = input("Enter the thesis claim or hypothesis: ").strip()
    if not claim:
        print("A thesis claim is required.", file=sys.stderr)
        return 2

    try:
        baseline_minutes = float(os.getenv("BASELINE_MINUTES", "180"))
    except ValueError:
        baseline_minutes = 180.0
    checkpoint_loop(claim, entries, baseline_minutes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())