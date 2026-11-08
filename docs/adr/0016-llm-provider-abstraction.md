# ADR 0016 — A provider port for the language model

- **Status:** Accepted
- **Date:** 2026-11-03

## Context
The assistant must work with no API key (development, CI, demos), with a hosted model in production, and with an on-premises model if a bank cannot send prompts out.

## Decision
The orchestrator depends on an `LlmProvider` port, with implementations selected by `LLM_PROVIDER`:
- **`fake`:** deterministic; answers from tool results with templates. Used by tests, CI and as the **kill switch**.
- **`anthropic`:** the official SDK, with server-side fallback to the default model.
- **`openai_compatible`:** any compatible endpoint, including Ollama.
- A **spy** provider (tests only) records prompts, to prove that PII never reaches a model.

Everything that makes the assistant safe lives **outside** the provider: input redaction, the read-only tool set, grounding checks and PII-leak checks. Swapping the model therefore cannot weaken those controls.

## Consequences
- Evaluation suites (50 golden, 20 attack) run against any provider. Only the hosted-model run needs a key.
- Provider-specific features (streaming formats, tool-call dialects) stay inside the adapter.
