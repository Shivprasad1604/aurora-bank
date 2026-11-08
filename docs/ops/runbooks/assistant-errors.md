# AssistantErrorRateHigh

**Fires when** more than 5% of assistant turns end in an error over 10 minutes.

**Impact:**
- Customers see "The assistant is unavailable right now".
- Nothing else is affected: the assistant is read-only, so no money or data changes are involved.

## Diagnose
1. **Intelligence & assistant** dashboard: turns by outcome, and answer p95.
2. Logs: search the intelligence logs for `assistant_turn_failed`. They show provider errors: rate limits, timeouts or authentication.
3. Is the provider configured? Check the assistant provider settings and the API key in the service's Render environment. The key never goes in Git.

## Act
- **Provider outage:** switch the provider to `fake` and restart intelligence. It serves template answers grounded in tool data. Tell support.
- **Rate limits:** lower concurrency or raise the provider quota.
- **Rejected key:** rotate it in the Render environment and redeploy.
