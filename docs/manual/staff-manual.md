# Aurora Ops — staff manual

Aurora Ops is the staff console at `/ops`. Everyone signs in with a username, password and authenticator code. **What you see depends on your role**; pages you may not use are not in the menu, and the servers refuse them even if you type the address.

| Role | Pages |
|---|---|
| Fraud analyst | Fraud monitoring, Alerts & cases, Rules & models |
| Fraud supervisor | The analyst pages, plus Audit log |
| Data analyst | Behaviour analytics, Recommendations, Assistant analytics |
| Compliance officer | Fraud monitoring, Rules & models (read), Audit log |

All customer data is shown **masked**: customers appear as initials, accounts as the last four digits. Screenshots are synthetic.

## 1. Fraud monitoring

![Fraud monitoring](img/ops-fraud.png)

A live view of the fraud programme: alerts per day by priority, the most common reason codes, value held and prevented, SLA breaches, the share of decisions made by the fail-safe policy (non-zero means the risk engine was unavailable), **Model health** (champion and challenger, drift), the active rules, and the customers with the most alerts (masked). **Open queue** takes you to your work.

## 2. Alerts and cases

![Alerts and cases](img/ops-alerts.png)

The queue is ordered by priority and SLA. Each row shows priority, **SLA state** (green, amber or breached), the masked customer, the amount, the reasons, the age and the status.

- Filter by **priority**.
- Choose **Assign to me** to take an alert. That opens the **case**, the investigation for that customer. All of a customer's alerts share one case.
- SLA targets: a critical alert must be picked up within 15 minutes and resolved within 2 hours; high within 1 and 8 hours; medium within 4 and 24 hours. A missed target moves the alert to the **supervisor's queue**, records an SLA breach in the case timeline, and counts toward the SLA-breach figure on Fraud monitoring.

### Working a case

![Case view](img/ops-case.png)

The case shows:
- **Customer** (masked) and whether outgoing payments are frozen. **Reveal contact details** needs a written reason of at least 10 characters. It is rate limited and written to the audit log.
- **Customer response** to "Was this you?" for each alert.
- For each **transfer**: the amount and payee, the payee's name check and reputation, the **reasons** behind the decision, a **chart of what pushed the score** (SHAP), and the status timeline.
- **Actions**, **Notes** and the **Case timeline**.

If a case holds several transfers, **Transfer to act on** (above the action buttons) chooses which one the payment actions apply to. It defaults to the newest transfer still on hold.

| Action | What it does | Who |
|---|---|---|
| Release held transfer | Lets the held payment continue | Analyst, supervisor |
| Reject transfer (return funds) | Cancels it and returns the money | Analyst, supervisor |
| Block payee account | Reports the beneficiary, which raises the risk of future payments to it | Analyst, supervisor |
| Freeze outgoing payments | Stops all outgoing payments for the customer | Analyst, supervisor |
| Unfreeze | Lifts a freeze | **Supervisor only** |
| Reimburse customer (needs approval) | Proposes a refund from the fraud write-off account | Analyst requests; a **different supervisor** approves |
| Close case | Records the outcome: genuine, account takeover or scam | Analyst; above ₹1,00,000 at risk a **different supervisor** must approve |

Every action asks you to confirm and is recorded in the timeline and the audit log. Notes are for your colleagues and are also audited.

**Approvals:** requests waiting for you appear on the Rules & models page and the supervisor's queue. You **cannot approve your own request**.

## 3. Rules and models

The page has three tabs: **Rules**, **Approvals** and **Models**.

### Rules: draft, test, submit
1. **Draft a rule:** a key (R and three digits), a name, a score weight (0–1000), an optional minimum band, and a condition in the rules language (JSON). Examples are in the form. The form rejects invalid conditions before saving.
2. **Backtest:** replays the draft over the last 30 days of labelled history and shows its precision, recall and how many alerts it would add. Always do this first.
3. **Submit** sends it for approval.
4. A supervisor sees it under **Approvals**, reads the summary and the backtest, and chooses **Approve** or **Reject**. Approval activates a new ruleset version.

Rules are never edited in place: every change is a new version.

![Rules and models](img/ops-rules.png)

**Ruleset history** lists every version. **Roll back** asks for approval to return to the previous ruleset.

### Models
**Champion vs challenger** compares the live model with the shadow model on live traffic: shadow scores so far, PR-AUC on labelled cases, alert rate and latency. The challenger never affects decisions. **Request promotion** is available once enough shadow scores exist, and needs a second person's approval. **Drift** shows which inputs have moved away from training data (PSI above 0.2 raises an alert).

## 4. Audit log

![Audit log](img/ops-audit.png)

Every state change is recorded: who, what, when, before and after, and why. Entries are chained by hash, so tampering is detectable.
- **Verify chain** recomputes the chain and reports the first broken link, if any.
- Compliance officers can also **Export CSV**.

## 5. Behaviour analytics

![Behaviour analytics](img/ops-analytics.png)

Daily, weekly and monthly active users, sessions per user, a **transfer funnel** (initiated, authorised, completed, dropped), feature adoption, daily engagement, the **segments** with their size and average spend, a spend heatmap by category and month, income against spend, and product affinity by segment. Data is pseudonymous and aggregated, and comes only from customers who consented. Definitions are in [../data/metrics.md](../data/metrics.md). Every chart has **View as table**.

## 6. Recommendations

![Recommendation performance](img/ops-recommendations.png)

Impressions, clicks, dismissals and applications per day and per product, with click-through and conversion rates. Use it to see whether recommendations help, and compare with the baseline in [../testing/reco-eval.md](../testing/reco-eval.md).

## 7. Assistant analytics

![Assistant analytics](img/ops-assistant.png)

Conversations per day, question categories, tool usage, latency, **guardrail triggers** (for example refusals to move money), thumbs-up rate and the latest evaluation runs. **Conversation review** lists answers with customer details removed; filter by thumbs up or down to find answers to improve.

## 8. Good practice

- Work the queue from the top: priority and SLA already encode urgency.
- Write the reason you reveal contact details for; someone will read it.
- Never approve something you asked for, and do not ask a colleague to approve without reading it.
- If a payment is only suspicious, **hold** it and contact the customer through the usual channel instead of rejecting it.
- When something looks wrong with the platform itself, see the [runbooks](../ops/runbooks/README.md) and the [support guide](../ops/support-guide.md).
