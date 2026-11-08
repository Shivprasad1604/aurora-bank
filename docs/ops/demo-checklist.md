# Demo checklist (PC + Cloudflare quick tunnel + Vercel)

Set-up is in [deployment.md](deployment.md). Demo scripts for the story itself (account takeover, scam) are in [../demo/](../demo/).

## The day before
- [ ] Windows is plugged in and sleep is off (Settings → Power: never sleep while plugged in). Do not let the PC hibernate mid-demo.
- [ ] Docker Desktop is allowed enough memory (6 GB or more) and nothing heavy is running. Close browsers and other heavy apps: with under about 3 GB of free RAM on a 16 GB PC, Docker stops answering.
- [ ] `python tools/tunnel_demo.py check` shows no `MISSING`.
- [ ] Authenticator app on your phone has the demo user's TOTP secret (from `infra/keycloak/dev-credentials.md`).
- [ ] Full rehearsal done once with `demo-start.bat` (below) on the network you will use. College Wi-Fi may block `trycloudflare.com`; if so, use your phone's hotspot.
- [ ] Fallback ready: you know how to run it locally (`make up`, then http://localhost:8000).

## 20 minutes before
- [ ] Double-click **demo-start.bat**. It starts Docker Desktop if needed, the containers (in dependency order: Postgres, Redis, Keycloak, then the services, then the workers and the BFF, then the proxy), the tunnel, rewrites `vercel.json` and redeploys on Vercel. Wait for **READY: open https://...**.
- [ ] Leave that window open (closing it stops the tunnel).
- [ ] Run `python tools/tunnel_demo.py verify` in a second window. Every line should say PASS; the "event stream" line is information only.
- [ ] Open the app in a private browser window and sign in once as the customer you will use. Open Mailpit at http://localhost:8025 in another tab (this is where one-time passwords arrive).

## During the demo
- [ ] Customer: sign in (password, then the authenticator code) → dashboard, accounts, spending insights.
- [ ] Payment: add or pick a payee → transfer → read the OTP from Mailpit → confirm. The status updates within 3 seconds (live updates use polling over the tunnel).
- [ ] Assistant: ask a question about balances. Over the tunnel the answer may appear all at once instead of word by word; that is expected.
- [ ] Fraud story: `make demo-ato` / `make demo-scam` need the dev stack's address; with this layout run them through the staff UI instead (sign in as staff `ana.analyst`, open the case queue).
- [ ] Staff: alert queue, cases, fraud monitoring, audit log.
- [ ] Say which parts are synthetic (all data) and that Aurora Bank is fictional.

## If something goes wrong
| Symptom | Do this |
|---|---|
| Page says the site cannot be reached after a restart | The tunnel address changed. Re-run **demo-start.bat**; wait for READY. |
| Sign-in redirects to an error page | Vercel URL differs from the one in `.env.tunnel`. Fix the URL (see deployment.md, "Keycloak imports its redirect addresses once"). |
| 502 or timeouts on /api | `docker compose ... ps` (project `pbipdemo`) — a service is unhealthy; `python tools/tunnel_demo.py up` restarts missing ones. |
| No OTP email | Open http://localhost:8025; the newest message has the code. Mailpit is only on the PC. |
| Internet drops | Show the local copy: `python tools/tunnel_demo.py stop`, then `make up` and http://localhost:8000. |

## After the demo
- [ ] Double-click **demo-stop.bat** (stops the tunnel and containers; data is kept).
- [ ] Optionally quit Docker Desktop to free memory.

## Optional: a real language model for the assistant (Google AI Studio)
The demo defaults to the built-in fake model. To use Gemini instead, put these in `infra/compose/.env.tunnel` (git-ignored; never paste the key into chat or commit it), then run `demo-start.bat`:

```
LLM_PROVIDER=openai-compatible
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
LLM_MODEL=gemini-3.5-flash
LLM_API_KEY=<your AI Studio key>
```
Model names change: `gemini-2.5-flash` already refuses new keys. List what your key can use with `GET https://generativelanguage.googleapis.com/v1beta/openai/models`. The model must support function calling. Answers take about 4-5 s, well under Vercel's 120 s proxy limit. **Quota:** the AI Studio free tier allowed only 20 requests per day for `gemini-3.5-flash` on 2026-11-08 and each question uses about two requests, so about 10 questions a day. Test earlier in the day sparingly, switch to Gemini just before the presentation, and keep `LLM_PROVIDER=fake` as the fallback (answers are rule-based but still grounded in your data). When the quota is spent the assistant says it is unavailable. Only synthetic data is sent, and personal data is redacted before any model call. Free-tier prompts may be used by Google to improve its products, so use synthetic data only.
