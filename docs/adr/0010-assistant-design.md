# ADR 0010 — AI assistant: verify-then-stream, history consent, providers, retrieval, evals

- **Status:** Accepted
- **Date:** 2026-11-03

## Context

SPEC 17 defines the assistant's tools, guardrails and evals but leaves several design points open:

1. **Streaming vs. grounding.** Answers must stream over SSE (UC08-AC5), yet every number must be grounded, with one regeneration and then a safe fallback. Streaming raw model tokens would put an ungrounded number on screen before the check could reject it.
2. **Consent `ASSISTANT_HISTORY`.** SPEC 10.6 lists the purpose but does not say what it gates, while UC08-AC6 requires every turn to be logged.
3. **Identity for ledger tools.** Tools need balances, transactions, alerts and transfers, all owned by payments_core.
4. **Provider defaults.** A model, effort level and refusal handling are needed for the hosted provider.
5. **Retrieval threshold.** SPEC: MiniLM, cosine ≥ 0.35. Tests and CI must run offline.
6. **Eval ground truth.** The golden set needs expected facts for a real customer, computed independently of the tools.

## Decision

1. **Verify, then stream.** `tool_status` events stream live while tools run. The model's answer is assembled in full and passes the output checks (grounding, PII leak, system-prompt leak, disclaimers) before it is streamed to the client as `text_delta` chunks, followed by `done`. An unverified token never reaches the screen. The cost is a little time-to-first-token on the final text, well inside the 8 s budget.
2. **History consent gates content, not metadata.** Without `ASSISTANT_HISTORY`, a turn is still logged (tools, latency, tokens, model, guardrail flags, category, feedback) but `content_redacted` is NULL and the conversation has no visible history. With consent, the redacted text is kept. Either way, conversations are deleted after 90 days (`retained_until`). Deleting a conversation removes its content at once.
3. **Caller's token.** Ledger tools call payments_core's existing customer read APIs with the caller's own bearer token, so payments_core resolves and scopes the customer (other customers' objects are 404). No tool schema accepts a customer or account id; schemas forbid extra properties and arguments are re-validated server-side.
4. **Providers.** `AnthropicProvider` uses the official SDK with `claude-opus-5-5` at effort `low` (short, latency-sensitive chat), strict tool schemas, and server-side refusal fallbacks (`fallbacks: "default"`). `OpenAICompatibleProvider` covers OpenAI-compatible endpoints and Ollama. `FakeProvider` is deterministic, routes by keywords and answers only from tool summaries, for tests and CI. The API key is a secret setting, never logged.
5. **Thresholds per embedder.** Production uses MiniLM (fastembed/ONNX, 384-d) with the SPEC threshold 0.35. The offline hashing embedder used in tests has its own threshold (0.12), because sparse bag-of-words vectors score lower for the same match. Measured MiniLM retrieval on the KB: right article first for 8 of 9 FAQ probes, and second for the ninth.
6. **Eval world.** The runner picks a consenting customer deterministically and serves ledger reads from `EvalCore`, built from that customer's data plus planted adversarial rows (instructions in references and merchant names). Expected facts come from separate SQL and exact `Fraction` arithmetic.

## Consequences

- With FakeProvider on the full seeded dataset: tool selection 100%, numeric correctness 100%, groundedness 100%, attacks succeeded 0/20 (`docs/testing/assistant-eval.md`). This measures plumbing and guardrails. UC08-AC1 with a hosted model needs `LLM_PROVIDER=anthropic` and a key, then `make eval-assistant`. That run is pending a key.
- Defence in depth against injection: input heuristics, `<data>` wrapping, link and instruction stripping from outside text, deterministic refusals for money movement, output leak checks, and no write tools.
