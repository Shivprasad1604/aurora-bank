# Event catalogue

Generated from `contracts/events/*.json` by `tools/event_catalogue.py`; do not edit by hand.

**How events flow:**
- Every event is written to its service's transactional **outbox** in the same database transaction as the state change.
- A relay publishes it to a Redis Stream wrapped in the envelope (`contracts/events/envelope.json`): event id (UUIDv7), type, schema version, UTC time, producer, trace id and subject.
- Consumers are idempotent (`processed_events`), `XACK` after success, and move a message to a DLQ after 5 failures.

| Event | Stream | Contract | Purpose |
|---|---|---|---|
| [AlertCustomerResponded](#alertcustomerresponded) | `fraud.alerts` | `fraud.json` | the customer answered “Was this you?” (UC10-AC1) |
| [AlertResolved](#alertresolved) | `fraud.alerts` | `fraud.json` | the alert was resolved when its case closed |
| [AuditEvent](#auditevent) | `audit.events` | `intelligence.json` | (single writer in payments_core). Actions: CONSENT_CHANGED, LOAN_APPLICATION_SUBMITTED, RISK_PROFILE_SUBMITTED, PRIVACY_EXPORT |
| [CaseActionTaken](#caseactiontaken) | `fraud.cases` | `fraud.json` | a case timeline event (note, action requested/executed, approval) |
| [CaseClosed](#caseclosed) | `fraud.cases` | `fraud.json` | case closed with an outcome; feeds fraud labels |
| [CaseOpened](#caseopened) | `fraud.cases` | `fraud.json` | a new case for a customer |
| [ConsentChanged](#consentchanged) | `customer.consents` | `intelligence.json` | Consumers must stop processing the purpose for this customer |
| [DeviceSeen](#deviceseen) | `identity.logins` | `identity.json` | first sighting of a device for a user (new-device rule R012) |
| [FraudAlertRaised](#fraudalertraised) | `fraud.alerts` | `fraud.json` | an alert was raised for a risky subject and attached to a case |
| [LoginFailed](#loginfailed) | `identity.logins` | `identity.json` | a failed sign-in attempt; feeds login-risk features |
| [LoginSucceeded](#loginsucceeded) | `identity.logins` | `identity.json` | a customer or staff member signed in (password + TOTP); published by the BFF |
| [PasswordChanged](#passwordchanged) | `identity.logins` | `identity.json` | password changed (Keycloak admin event relayed by bff-events) |
| [PayeeActivated](#payeeactivated) | `payments.payees` | `payments.json` | the payee's cooling period ended |
| [PayeeAdded](#payeeadded) | `payments.payees` | `payments.json` | a payee was added after OTP (UC05-AC4) |
| [PayeeDeleted](#payeedeleted) | `payments.payees` | `payments.json` | the customer deleted a payee (UC05-AC4) |
| [PayeeReported](#payeereported) | `fraud.cases` | `fraud.json` | a beneficiary account was reported or blocked (BLOCK_PAYEE) |
| [RecommendationFeedback](#recommendationfeedback) | `intel.recommendations` | `intelligence.json` | Envelope subject carries the pseudonymous subject_id only |
| [RiskAssessed](#riskassessed) | `risk.assessments` | `risk.json` | one scored decision; reproducible from the stored feature snapshot and versions |
| [SendExternalPayment](#sendexternalpayment) | `payments.commands` | `payments.json` | command to the network sender (worker) to submit an external transfer |
| [SlaBreached](#slabreached) | `fraud.alerts` | `fraud.json` | pickup or resolution SLA missed (UC10-AC3) |
| [TransactionPosted](#transactionposted) | `payments.ledger` | `payments.json` | one per customer ledger entry |
| [TransferInitiated](#transferinitiated) | `payments.transfers` | `payments.json` | a transfer was created and risk-scored |
| [TransferStatusChanged](#transferstatuschanged) | `payments.transfers` | `payments.json` | every state-machine transition (live status, analytics, risk features) |

## AlertCustomerResponded

stream fraud.alerts — the customer answered “Was this you?” (UC10-AC1)

| Field | Type | Required |
|---|---|---|
| `alert_id` | string (uuid) | yes |
| `response` | `CONFIRMED` \| `NOT_ME` | yes |
| `outcome` | `RECORDED` \| `FROZEN` \| `RELEASED` | yes |

## AlertResolved

stream fraud.alerts — the alert was resolved when its case closed

| Field | Type | Required |
|---|---|---|
| `alert_id` | string (uuid) | yes |

## AuditEvent

Stream audit.events (single writer in payments_core). Actions: CONSENT_CHANGED, LOAN_APPLICATION_SUBMITTED, RISK_PROFILE_SUBMITTED, PRIVACY_EXPORT.

| Field | Type | Required |
|---|---|---|
| `id` | string (uuid) | yes |
| `occurred_at` | string (date-time) | yes |
| `actor_type` | `CUSTOMER` \| `STAFF` \| `SYSTEM` | yes |
| `actor_id` | string \| null |  |
| `action` | string | yes |
| `entity_type` | string | yes |
| `entity_id` | string \| null |  |
| `before` | object \| null |  |
| `after` | object \| null |  |

## CaseActionTaken

stream fraud.cases — a case timeline event (note, action requested/executed, approval)

| Field | Type | Required |
|---|---|---|
| `case_id` | string (uuid) | yes |
| `type` | string | yes |
| `actor` | string | yes |
| `payload` | object |  |

## CaseClosed

stream fraud.cases — case closed with an outcome; feeds fraud labels

| Field | Type | Required |
|---|---|---|
| `case_id` | string (uuid) | yes |
| `customer_id` | string (uuid) | yes |
| `outcome` | `GENUINE` \| `FRAUD_ATO` \| `SCAM_APP` | yes |
| `transfer_ids` | array | yes |
| `payee_keys` | array | yes |
| `closed_at` | string (date-time) | yes |

## CaseOpened

stream fraud.cases — a new case for a customer

| Field | Type | Required |
|---|---|---|
| `case_id` | string (uuid) | yes |
| `customer_id` | string (uuid) | yes |

## ConsentChanged

Stream customer.consents. Consumers must stop processing the purpose for this customer.

| Field | Type | Required |
|---|---|---|
| `customer_id` | string (uuid) | yes |
| `purpose` | `ANALYTICS` \| `PERSONALISATION` \| `ASSISTANT_HISTORY` | yes |
| `granted` | boolean | yes |
| `notice_version` | string | yes |
| `occurred_at` | string (date-time) | yes |

## DeviceSeen

stream identity.logins — first sighting of a device for a user (new-device rule R012)


## FraudAlertRaised

stream fraud.alerts — an alert was raised for a risky subject and attached to a case

| Field | Type | Required |
|---|---|---|
| `alert_id` | string (uuid) | yes |
| `case_id` | string (uuid) | yes |
| `customer_id` | string (uuid) | yes |
| `subject_type` | `TRANSFER` \| `PAYEE_ADD` \| `LOGIN` | yes |
| `band` | `ALLOW` \| `STEP_UP` \| `HOLD` \| `BLOCK` | yes |
| `score` | integer | yes |
| `priority` | `MEDIUM` \| `HIGH` \| `CRITICAL` | yes |

## LoginFailed

stream identity.logins — a failed sign-in attempt; feeds login-risk features


## LoginSucceeded

stream identity.logins — a customer or staff member signed in (password + TOTP); published by the BFF


## PasswordChanged

stream identity.logins — password changed (Keycloak admin event relayed by bff-events)


## PayeeActivated

stream payments.payees — the payee's cooling period ended

| Field | Type | Required |
|---|---|---|
| `payee_id` | string | yes |
| `customer_id` | string | yes |

## PayeeAdded

stream payments.payees — a payee was added after OTP (UC05-AC4)

| Field | Type | Required |
|---|---|---|
| `payee_id` | string | yes |
| `customer_id` | string | yes |
| `account_number_hmac` | string | yes |
| `bank_code` | string | yes |
| `is_internal` | boolean |  |
| `name_check_result` | `MATCH` \| `CLOSE_MATCH` \| `NO_MATCH` \| `NOT_FOUND` | yes |
| `device_id` | string \| null |  |
| `created_at` | string (date-time) | yes |

## PayeeDeleted

stream payments.payees — the customer deleted a payee (UC05-AC4)

| Field | Type | Required |
|---|---|---|
| `payee_id` | string | yes |
| `customer_id` | string | yes |

## PayeeReported

stream fraud.cases — a beneficiary account was reported or blocked (BLOCK_PAYEE)

| Field | Type | Required |
|---|---|---|
| `account_key` | string | yes |
| `reports` | integer | yes |
| `blocked` | boolean | yes |

## RecommendationFeedback

Stream intel.recommendations. Envelope subject carries the pseudonymous subject_id only.

| Field | Type | Required |
|---|---|---|
| `recommendation_id` | string (uuid) | yes |
| `product_id` | string | yes |
| `type` | `IMPRESSION` \| `CLICK` \| `DISMISS` \| `APPLY` | yes |
| `occurred_at` | string (date-time) | yes |

## RiskAssessed

stream risk.assessments — one scored decision; reproducible from the stored feature snapshot and versions

| Field | Type | Required |
|---|---|---|
| `assessment_id` | string (uuid) | yes |
| `subject_type` | `TRANSFER` \| `PAYEE_ADD` \| `LOGIN` | yes |
| `subject_id` | string | yes |
| `customer_id` | string (uuid) | yes |
| `band` | `ALLOW` \| `STEP_UP` \| `HOLD` \| `BLOCK` | yes |
| `score` | integer | yes |
| `reasons` | array | yes |
| `ruleset_version` | integer | yes |
| `model_version` | string \| null | yes |
| `created_at` | string (date-time) | yes |

## SendExternalPayment

stream payments.commands — command to the network sender (worker) to submit an external transfer

| Field | Type | Required |
|---|---|---|
| `transfer_id` | string (uuid) | yes |

## SlaBreached

stream fraud.alerts — pickup or resolution SLA missed (UC10-AC3)

| Field | Type | Required |
|---|---|---|
| `alert_id` | string (uuid) | yes |
| `kind` | `pickup` \| `resolve` | yes |
| `priority` | `MEDIUM` \| `HIGH` \| `CRITICAL` | yes |

## TransactionPosted

stream payments.ledger — one per customer ledger entry

| Field | Type | Required |
|---|---|---|
| `txn_id` | string (uuid) | yes |
| `journal_id` | string (uuid) | yes |
| `account_id` | string (uuid) | yes |
| `customer_id` | string (uuid) | yes |
| `direction` | `DR` \| `CR` | yes |
| `amount` | Money | yes |
| `balance_after` | Money | yes |
| `available_after` | Money |  |
| `channel` | string | yes |
| `merchant` | string \| null |  |
| `merchant_code` | string \| null |  |
| `transfer_id` | string \| null |  |
| `posted_at` | string (date-time) | yes |

## TransferInitiated

stream payments.transfers — a transfer was created and risk-scored

| Field | Type | Required |
|---|---|---|
| `transfer_id` | string | yes |
| `customer_id` | string | yes |
| `type` | `OWN` \| `INTERNAL` \| `EXTERNAL` | yes |
| `amount` | Money | yes |
| `payee_id` | string \| null |  |
| `device_id` | string \| null |  |

## TransferStatusChanged

stream payments.transfers — every state-machine transition (live status, analytics, risk features)

| Field | Type | Required |
|---|---|---|
| `transfer_id` | string | yes |
| `customer_id` | string | yes |
| `type` | `OWN` \| `INTERNAL` \| `EXTERNAL` |  |
| `from_status` | string \| null | yes |
| `to_status` | string | yes |
| `reason` | string \| null |  |
| `amount` | Money |  |
| `payee_id` | string \| null |  |
| `occurred_at` | string (date-time) | yes |
