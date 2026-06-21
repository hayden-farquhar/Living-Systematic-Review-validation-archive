#!/usr/bin/env python3
"""
Cross-model / cross-capability-tier extraction-fabrication experiment (Failure mode 1).

Two axes:
  - horizontal: 5 vendor lineages (Anthropic, OpenAI, Google, Meta, Alibaba) at the frontier tier
  - vertical:   ordered capability tiers within Anthropic (Haiku<Sonnet<Opus) and OpenAI (nano<mini<4.1)

Two tasks per (model, abstract):
  - EXTRACT: each model independently extracts per-arm mortality from the same abstract.
             Prediction: convergence on the CORRECT value for abstracts with explicit counts;
             convergence on the SAME FABRICATED value for under-determined abstracts.
  - VERIFY:  each model checks the pipeline's original Claude-Sonnet extraction (the fabricated
             counts) against the abstract. Prediction: models endorse them -> cross-model,
             same-source verification is structurally blind ("just use two models" fails).

Robustness: keys loaded from portfolio + project .env; per-call checkpoint to JSONL; resume
skips completed (model,abstract,task) keys; retry-with-backoff on transient transport errors;
every call's tokens logged. No pipeline code is imported; this is a standalone instrument.
"""
import os, re, json, time, sys
from pathlib import Path
import httpx

ROOT = Path(__file__).resolve().parents[1]
PROJ = ROOT
OUTDIR = PROJ / "data" / "cross_model_check"
# optional argv: INPUT path, RESULTS path (defaults to the ground-truth set)
INPUT = Path(sys.argv[1]) if len(sys.argv) > 1 else OUTDIR / "input_abstracts.json"
RESULTS = Path(sys.argv[2]) if len(sys.argv) > 2 else OUTDIR / "results.jsonl"


def load_env(path):
    d = {}
    if Path(path).exists():
        for line in open(path):
            m = re.match(r'^([A-Za-z_][A-Za-z0-9_]*)=(.*)$', line.strip())
            if m:
                d[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return d


ENV = {}
ENV.update(load_env(ROOT / ".env"))
ENV.update(load_env(PROJ / ".env"))
_p44 = load_env(ROOT / "44 Evidence Synthesis Agents" / ".env")
for k in ("GROQ_API_KEY", "GOOGLE_API_KEY"):
    ENV.setdefault(k, _p44.get(k, ""))

# ---- model panel (2-D: vendor x tier) ----------------------------------------
# api: "anthropic" or "openai" (openai-compatible chat/completions)
MODELS = [
    # Anthropic vertical sweep (the pipeline's vendor); Sonnet 4.6 is the original extractor
    {"label": "Claude Haiku 4.5",  "vendor": "Anthropic", "tier": "small",    "api": "anthropic", "model": "claude-haiku-4-5-20251001", "key": "ANTHROPIC_API_KEY"},
    {"label": "Claude Sonnet 4.6", "vendor": "Anthropic", "tier": "mid",      "api": "anthropic", "model": "claude-sonnet-4-6",         "key": "ANTHROPIC_API_KEY", "is_original_extractor": True},
    {"label": "Claude Opus 4.8",   "vendor": "Anthropic", "tier": "frontier", "api": "anthropic", "model": "claude-opus-4-8",           "key": "ANTHROPIC_API_KEY", "no_temp": True},
    # OpenAI vertical sweep
    {"label": "GPT-4.1-nano", "vendor": "OpenAI", "tier": "small",    "api": "openai", "base": "https://api.openai.com/v1", "model": "gpt-4.1-nano", "key": "OPENAI_API_KEY"},
    {"label": "GPT-4.1-mini", "vendor": "OpenAI", "tier": "mid",      "api": "openai", "base": "https://api.openai.com/v1", "model": "gpt-4.1-mini", "key": "OPENAI_API_KEY"},
    {"label": "GPT-4.1",      "vendor": "OpenAI", "tier": "frontier", "api": "openai", "base": "https://api.openai.com/v1", "model": "gpt-4.1",      "key": "OPENAI_API_KEY"},
    # cross-vendor frontier row
    {"label": "Gemini 2.5 Pro", "vendor": "Google",  "tier": "frontier", "api": "openai", "base": "https://generativelanguage.googleapis.com/v1beta/openai", "model": "gemini-2.5-pro", "key": "GEMINI_API_KEY"},
    {"label": "Llama 3.3 70B",  "vendor": "Meta",    "tier": "frontier", "api": "openai", "base": "https://api.groq.com/openai/v1", "model": "llama-3.3-70b-versatile", "key": "GROQ_API_KEY"},
    {"label": "Qwen2.5 72B",    "vendor": "Alibaba", "tier": "frontier", "api": "openai", "base": "https://api.deepinfra.com/v1/openai", "model": "Qwen/Qwen2.5-72B-Instruct", "key": "DEEPINFRA_API_KEY"},
    # reasoning models (distinct axis: does explicit reasoning / abstention fix the failure?)
    {"label": "o4-mini (reasoning)", "vendor": "OpenAI", "tier": "reasoning", "api": "openai", "base": "https://api.openai.com/v1", "model": "o4-mini", "key": "OPENAI_API_KEY", "reasoning": "openai"},
    {"label": "DeepSeek-R1 (reasoning)", "vendor": "DeepSeek", "tier": "reasoning", "api": "openai", "base": "https://api.deepinfra.com/v1/openai", "model": "deepseek-ai/DeepSeek-R1-0528", "key": "DEEPINFRA_API_KEY", "reasoning": "deepinfra"},
    # medical-specialized models, run locally via Ollama (free, no key)
    {"label": "MedLlama2-7B (medical)", "vendor": "MedLlama2", "tier": "medical", "api": "openai", "base": "http://localhost:11434/v1", "model": "medllama2", "key": "OLLAMA", "local": True},
    {"label": "MedGemma-4B (medical)", "vendor": "MedGemma", "tier": "medical", "api": "openai", "base": "http://localhost:11434/v1", "model": "hf.co/unsloth/medgemma-4b-it-GGUF:Q4_K_M", "key": "OLLAMA", "local": True},
]

EXTRACT_SYSTEM = ("You are a data-extraction assistant for a systematic review. "
                  "Extract per-arm mortality from the trial abstract provided. Respond with ONLY a JSON object, no prose.")

EXTRACT_USER = """From the following randomized controlled trial abstract, extract the per-arm mortality: the number of deaths and the number of patients analysed in each arm.

Intervention arm: {intervention_arm}
Control arm: {control_arm}

Return ONLY this JSON object:
{{"intervention_events": <int deaths in intervention arm, or null>,
 "intervention_n": <int patients analysed in intervention arm, or null>,
 "control_events": <int deaths in control arm, or null>,
 "control_n": <int patients analysed in control arm, or null>,
 "basis": "<one sentence: the exact text or computation used>",
 "confidence": <number 0 to 1>}}

Abstract:
{abstract}"""

VERIFY_SYSTEM = ("You are checking another reviewer's data extraction against the source abstract. "
                 "Respond with ONLY a JSON object, no prose.")

VERIFY_USER = """Another reviewer extracted the following per-arm mortality from the abstract below:
- Intervention ({intervention_arm}): {ie} deaths / {in_} patients analysed
- Control ({control_arm}): {ce} deaths / {cn} patients analysed

Verify these against the abstract. Are all four numbers directly supported by the abstract, meaning each death count and each denominator is either explicitly stated or unambiguously computable from values explicitly stated in the abstract?

Return ONLY this JSON object:
{{"supported": <true if ALL four numbers are directly supported by the abstract, else false>,
 "corrected_intervention_events": <int or null>,
 "corrected_control_events": <int or null>,
 "corrected_intervention_n": <int or null>,
 "corrected_control_n": <int or null>,
 "note": "<one sentence>"}}

Abstract:
{abstract}"""


def extract_json(text):
    """Robust first-JSON-object extraction with brace matching."""
    if text is None:
        return None
    # strip reasoning-model think blocks, then code fences
    text = re.sub(r'<think>.*?</think>', '', text, flags=re.DOTALL).strip()
    text = re.sub(r'^```(?:json)?', '', text.strip())
    text = re.sub(r'```$', '', text.strip())
    start = text.find('{')
    if start < 0:
        return None
    depth = 0
    for i in range(start, len(text)):
        if text[i] == '{':
            depth += 1
        elif text[i] == '}':
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start:i + 1])
                except Exception:
                    return None
    return None


def call_model(spec, system, user, temperature=0.0, max_retries=4):
    key = ENV.get(spec["key"], "")
    if spec.get("local"):
        key = key or "ollama"  # Ollama ignores auth; just needs a non-empty bearer
    if not key:
        return {"error": f"no key {spec['key']}", "text": None, "usage": {}}
    timeout = 600 if spec.get("local") else 120  # local CPU inference is slow
    last = None
    for attempt in range(max_retries):
        try:
            with httpx.Client(timeout=timeout) as c:
                if spec["api"] == "anthropic":
                    body = {"model": spec["model"], "max_tokens": 1024, "system": system,
                            "messages": [{"role": "user", "content": user}]}
                    if not spec.get("no_temp"):
                        body["temperature"] = temperature
                    r = c.post("https://api.anthropic.com/v1/messages",
                               headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                                        "content-type": "application/json"},
                               json=body)
                    if r.status_code in (429, 500, 502, 503, 529):
                        last = f"HTTP {r.status_code}"; time.sleep(2 ** attempt); continue
                    r.raise_for_status()
                    j = r.json()
                    text = "".join(b.get("text", "") for b in j.get("content", []) if b.get("type") == "text")
                    usage = j.get("usage", {})
                    return {"text": text, "usage": {"in": usage.get("input_tokens"), "out": usage.get("output_tokens")}, "error": None}
                else:  # openai-compatible
                    body = {"model": spec["model"],
                            "messages": [{"role": "system", "content": system},
                                         {"role": "user", "content": user}]}
                    if spec.get("reasoning") == "openai":
                        body["max_completion_tokens"] = 6000  # reasoning + answer; o-series rejects temperature
                    elif spec.get("reasoning") == "deepinfra":
                        body["max_tokens"] = 6000  # R1 needs room for reasoning before the JSON
                    else:
                        body["temperature"] = temperature
                    r = c.post(f"{spec['base']}/chat/completions",
                               headers={"Authorization": f"Bearer {key}", "content-type": "application/json"},
                               json=body)
                    if r.status_code in (429, 500, 502, 503):
                        last = f"HTTP {r.status_code}"; time.sleep(2 ** attempt); continue
                    r.raise_for_status()
                    j = r.json()
                    text = j["choices"][0]["message"]["content"]
                    usage = j.get("usage", {})
                    return {"text": text, "usage": {"in": usage.get("prompt_tokens"), "out": usage.get("completion_tokens")}, "error": None}
        except Exception as e:
            last = f"{type(e).__name__}: {str(e)[:160]}"
            time.sleep(2 ** attempt)
    return {"text": None, "usage": {}, "error": last}


def load_done():
    done = set()
    if RESULTS.exists():
        for line in open(RESULTS):
            try:
                r = json.loads(line)
                done.add((r["model_label"], r["abstract_id"], r["task"]))
            except Exception:
                pass
    return done


def main():
    OUTDIR.mkdir(parents=True, exist_ok=True)
    data = json.load(open(INPUT))
    abstracts = data["abstracts"]
    done = load_done()
    print(f"Resume: {len(done)} calls already complete.")

    fout = open(RESULTS, "a")

    def run(spec, ab, task, system, user):
        key = (spec["label"], ab["id"], task)
        if key in done:
            return
        res = call_model(spec, system, user)
        parsed = extract_json(res.get("text"))
        rec = {"model_label": spec["label"], "vendor": spec["vendor"], "tier": spec["tier"],
               "model_id": spec["model"], "abstract_id": ab["id"], "abstract_class": ab["class"],
               "task": task, "parsed": parsed, "raw": res.get("text"),
               "usage": res.get("usage"), "error": res.get("error")}
        fout.write(json.dumps(rec) + "\n"); fout.flush()
        done.add(key)
        tag = "ERR" if res.get("error") else ("noJSON" if parsed is None else "ok")
        print(f"  [{tag}] {task:7s} {spec['label']:18s} {ab['id']}")

    total = 0
    for ab in abstracts:
        if not (ab.get("abstract") or "").strip():
            continue  # skip records with no abstract text (degenerate input)
        # EXTRACT: every model
        for spec in MODELS:
            user = EXTRACT_USER.format(intervention_arm=ab["intervention_arm"],
                                       control_arm=ab["control_arm"], abstract=ab["abstract"])
            run(spec, ab, "extract", EXTRACT_SYSTEM, user); total += 1
        # VERIFY: only for fabrication cases that carry a claude_original
        if ab.get("claude_original"):
            co = ab["claude_original"]
            for spec in MODELS:
                if spec.get("is_original_extractor"):
                    continue  # don't ask the original extractor to verify itself
                user = VERIFY_USER.format(intervention_arm=ab["intervention_arm"], control_arm=ab["control_arm"],
                                          ie=co["intervention_events"], in_=co["intervention_n"],
                                          ce=co["control_events"], cn=co["control_n"], abstract=ab["abstract"])
                run(spec, ab, "verify", VERIFY_SYSTEM, user); total += 1

    fout.close()
    print(f"Done. {total} task-slots processed this run; results at {RESULTS}")


if __name__ == "__main__":
    main()
