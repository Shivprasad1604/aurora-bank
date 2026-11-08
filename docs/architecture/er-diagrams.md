# Entity-relationship diagrams

One diagram per schema, generated from the foreign keys by `tools/data_dictionary.py`. Only keys declared in the database are drawn: references between services (for example `customer_id`) are deliberately not foreign keys, because each service owns its schema.

## `payments`

```mermaid
erDiagram
  accounts {
    uuid id PK
    uuid customer_id
    text account_number_enc
    character_varying account_number_hmac
    character_varying last4
    character_varying type
    character currency
    character_varying status
    timestamp_with_time_zone opened_at
    character_varying nickname
    timestamp_with_time_zone created_at
    timestamp_with_time_zone updated_at
    integer version
  }
  alembic_version {
    character_varying version_num PK
  }
  auth_challenges {
    uuid id PK
    uuid customer_id
    character_varying purpose
    uuid subject_id
    character binding_hash
    character code_hash
    integer attempts
    integer max_attempts
    integer resend_count
    timestamp_with_time_zone last_sent_at
    timestamp_with_time_zone expires_at
    timestamp_with_time_zone consumed_at
    timestamp_with_time_zone created_at
  }
  balances {
    uuid ledger_account_id PK
    bigint ledger_minor
    bigint available_minor
    boolean allow_negative
    integer version
    timestamp_with_time_zone updated_at
  }
  customer_profile {
    uuid customer_id PK
    date dob
    character_varying age_band
    character_varying city
    integer city_tier
    character_varying employment_type
    character_varying income_band
    text email_enc
    text phone_enc
    character_varying email_hmac
    character_varying phone_hmac
    timestamp_with_time_zone created_at
    timestamp_with_time_zone updated_at
  }
  customers_ref {
    uuid customer_id PK
    character_varying keycloak_sub
    character_varying display_name
    character_varying tier
    boolean outgoing_frozen
    character_varying frozen_reason
    timestamp_with_time_zone frozen_at
    timestamp_with_time_zone created_at
    timestamp_with_time_zone updated_at
    integer version
  }
  holds {
    uuid id PK
    uuid ledger_account_id
    uuid transfer_id
    bigint amount_minor
    character_varying status
    timestamp_with_time_zone expires_at
    timestamp_with_time_zone created_at
    timestamp_with_time_zone updated_at
  }
  idempotency_records {
    uuid customer_id PK
    character_varying key PK
    character_varying request_hash
    integer response_status
    jsonb response_body
    timestamp_with_time_zone expires_at
    timestamp_with_time_zone created_at
  }
  journal_entries {
    uuid id PK
    uuid journal_id
    uuid ledger_account_id
    character_varying direction
    bigint amount_minor
    bigint balance_after_minor
    timestamp_with_time_zone posted_at
  }
  journals {
    uuid id PK
    character_varying type
    uuid transfer_id
    character_varying narrative
    character_varying channel
    character_varying merchant
    character_varying merchant_code
    character_varying category
    character currency
    timestamp_with_time_zone posted_at
    character_varying created_by
  }
  ledger_accounts {
    uuid id PK
    character_varying kind
    uuid account_id
    character_varying system_code
    character currency
    timestamp_with_time_zone created_at
  }
  limit_policies {
    uuid id PK
    character_varying tier
    character_varying limit_type
    bigint amount_minor
    integer count
    boolean active
    timestamp_with_time_zone effective_from
  }
  notifications {
    uuid id PK
    uuid customer_id
    character_varying type
    character_varying title
    text body
    character_varying channel
    timestamp_with_time_zone read_at
    character_varying related_entity
    timestamp_with_time_zone created_at
  }
  outbox {
    uuid id PK
    character_varying stream
    character_varying event_type
    jsonb payload
    jsonb headers
    timestamp_with_time_zone created_at
    timestamp_with_time_zone published_at
    integer attempts
  }
  payees {
    uuid id PK
    uuid customer_id
    character_varying display_name
    text account_number_enc
    character_varying account_number_hmac
    character_varying last4
    character_varying bank_code
    boolean is_internal
    uuid internal_account_id
    character_varying name_check_result
    integer name_check_score
    character_varying matched_name_masked
    boolean no_match_acknowledged
    character_varying status
    timestamp_with_time_zone cooling_until
    timestamp_with_time_zone deleted_at
    timestamp_with_time_zone created_at
    timestamp_with_time_zone updated_at
    integer version
  }
  processed_events {
    uuid event_id PK
    character_varying consumer PK
    timestamp_with_time_zone processed_at
  }
  reconciliation_runs {
    uuid id PK
    timestamp_with_time_zone run_at
    integer journals_checked
    integer breaks_found
    jsonb details
  }
  transfer_events {
    uuid id PK
    uuid transfer_id
    character_varying from_status
    character_varying to_status
    character_varying reason
    character_varying actor
    timestamp_with_time_zone occurred_at
  }
  transfers {
    uuid id PK
    uuid customer_id
    character_varying idempotency_key
    character_varying request_hash
    character_varying type
    uuid source_account_id
    uuid destination_account_id
    uuid payee_id
    bigint amount_minor
    bigint fee_minor
    bigint tax_minor
    character currency
    character_varying reference
    character_varying status
    uuid risk_assessment_id
    character_varying risk_band
    integer risk_score
    jsonb risk_reasons
    character_varying risk_decision_source
    timestamp_with_time_zone risk_scored_at
    jsonb scam_questionnaire
    uuid challenge_id
    uuid hold_id
    character_varying network_ref
    character_varying failure_code
    character_varying device_id
    inet ip_address
    character_varying city
    timestamp_with_time_zone completed_at
    timestamp_with_time_zone created_at
    timestamp_with_time_zone updated_at
    integer version
  }
  customers_ref ||--o{ accounts : has
  ledger_accounts ||--o{ balances : has
  customers_ref ||--o{ customer_profile : has
  ledger_accounts ||--o{ holds : has
  journals ||--o{ journal_entries : has
  ledger_accounts ||--o{ journal_entries : has
  accounts ||--o{ ledger_accounts : has
  customers_ref ||--o{ payees : has
  accounts ||--o{ payees : has
  transfers ||--o{ transfer_events : has
  customers_ref ||--o{ transfers : has
  accounts ||--o{ transfers : has
  payees ||--o{ transfers : has
  accounts ||--o{ transfers : has
```

## `fraud_ops`

```mermaid
erDiagram
  alerts {
    uuid id PK
    uuid customer_id
    uuid risk_assessment_id
    uuid transfer_id
    character_varying subject_type
    integer score
    character_varying band
    jsonb reasons
    bigint amount_minor
    character_varying priority
    character_varying status
    character_varying queue
    character_varying assigned_to
    timestamp_with_time_zone sla_pickup_due
    timestamp_with_time_zone sla_resolve_due
    timestamp_with_time_zone picked_up_at
    timestamp_with_time_zone escalated_at
    timestamp_with_time_zone resolve_breached_at
    character_varying customer_response
    timestamp_with_time_zone customer_responded_at
    uuid case_id
    uuid source_event_id
    timestamp_with_time_zone resolved_at
    timestamp_with_time_zone created_at
    timestamp_with_time_zone updated_at
    integer version
  }
  approval_requests {
    uuid id PK
    character_varying kind
    uuid case_id
    uuid action_id
    character_varying summary
    jsonb payload
    character_varying maker_id
    character_varying status
    character_varying checker_id
    timestamp_with_time_zone created_at
    timestamp_with_time_zone decided_at
  }
  case_actions {
    uuid id PK
    uuid case_id
    character_varying action
    jsonb params
    character_varying status
    character_varying maker_id
    character_varying checker_id
    character_varying idempotency_key
    timestamp_with_time_zone created_at
    timestamp_with_time_zone executed_at
  }
  case_events {
    uuid id PK
    uuid case_id
    character_varying type
    character_varying actor_id
    jsonb payload
    timestamp_with_time_zone occurred_at
  }
  cases {
    uuid id PK
    uuid customer_id
    character_varying status
    character_varying assignee_id
    character_varying priority
    bigint amount_at_risk_minor
    character_varying outcome
    character_varying outcome_notes
    character_varying closed_by
    character_varying approved_by
    timestamp_with_time_zone closed_at
    timestamp_with_time_zone created_at
    timestamp_with_time_zone updated_at
    integer version
  }
  fraud_labels {
    uuid id PK
    character_varying entity_type
    character_varying entity_id
    character_varying label
    character_varying source
    uuid case_id
    timestamp_with_time_zone labelled_at
  }
  payee_reputation {
    character_varying account_number_hmac PK
    character_varying bank_code PK
    integer confirmed_reports
    timestamp_with_time_zone last_reported_at
    boolean blocked
  }
  processed_events {
    uuid event_id PK
    character_varying consumer PK
    timestamp_with_time_zone processed_at
  }
  staff_ref {
    character_varying staff_id PK
    character_varying keycloak_sub
    character_varying display_name
    ARRAY roles
    ARRAY queues
    uuid linked_customer_id
    timestamp_with_time_zone created_at
  }
  cases ||--o{ alerts : has
  cases ||--o{ approval_requests : has
  cases ||--o{ case_actions : has
  cases ||--o{ case_events : has
```

## `network`

```mermaid
erDiagram
  external_accounts {
    character_varying bank_code PK
    character_varying account_number_hmac PK
    text account_number_enc
    character_varying holder_name
    character_varying status
    boolean is_mule
  }
  network_payments {
    uuid id PK
    character_varying network_ref
    character_varying originator_ref
    bigint amount_minor
    character_varying bank_code
    character_varying account_number_hmac
    character_varying status
    character_varying planned_outcome
    timestamp_with_time_zone settle_at
    text callback_url
    integer callback_attempts
    timestamp_with_time_zone callback_delivered_at
    character_varying reject_reason
    timestamp_with_time_zone received_at
    timestamp_with_time_zone settled_at
  }
```

## `audit`

```mermaid
erDiagram
  audit_events {
    bigint seq PK
    uuid id
    timestamp_with_time_zone occurred_at
    character_varying actor_type
    character_varying actor_id
    character_varying action
    character_varying entity_type
    character_varying entity_id
    jsonb before
    jsonb after
    character_varying reason
    inet ip
    character_varying user_agent
    character_varying device_id
    character_varying trace_id
    character prev_hash
    character hash
  }
```

## `risk`

```mermaid
erDiagram
  alembic_version {
    character_varying version_num PK
  }
  approval_requests {
    uuid id PK
    character_varying kind
    character_varying subject_id
    character_varying summary
    jsonb payload
    character_varying maker_id
    character_varying status
    character_varying checker_id
    character_varying decision_reason
    timestamp_with_time_zone created_at
    timestamp_with_time_zone decided_at
  }
  assessments {
    uuid id PK
    character_varying subject_type
    character_varying subject_id
    character_varying customer_id
    integer score
    character_varying band
    integer rule_score
    integer ml_score
    character_varying floor_band
    jsonb reasons
    jsonb features
    jsonb fired_rules
    character_varying model_version
    integer ruleset_version
    character_varying shadow_model_version
    integer shadow_score
    integer latency_ms
    character_varying decision_source
    timestamp_with_time_zone created_at
  }
  backtests {
    uuid id PK
    uuid rule_id
    timestamp_with_time_zone period_start
    timestamp_with_time_zone period_end
    integer alerts_before
    integer alerts_after
    integer added_tp
    integer added_fp
    integer removed_tp
    integer removed_fp
    jsonb details
    timestamp_with_time_zone created_at
  }
  drift_reports {
    uuid id PK
    timestamp_with_time_zone run_at
    character_varying model_version
    jsonb feature_psi
    double_precision score_psi
    jsonb alert_rate_by_band
  }
  fraud_labels {
    character_varying entity_id PK
    character_varying label
    character_varying source
    timestamp_with_time_zone labelled_at
  }
  model_deployments {
    uuid id PK
    character_varying model_name
    character_varying model_version
    character_varying role
    character_varying status
    character_varying requested_by
    character_varying approved_by
    timestamp_with_time_zone activated_at
    jsonb metrics
    timestamp_with_time_zone created_at
  }
  outbox {
    uuid id PK
    character_varying stream
    character_varying event_type
    jsonb payload
    jsonb headers
    timestamp_with_time_zone created_at
    timestamp_with_time_zone published_at
    integer attempts
  }
  processed_events {
    uuid event_id PK
    character_varying consumer PK
    timestamp_with_time_zone processed_at
  }
  rules {
    uuid id PK
    character_varying rule_key
    integer version
    character_varying name
    character_varying description
    jsonb condition
    integer score_weight
    boolean is_hard_floor
    character_varying floor_band
    character_varying status
    character_varying maker_id
    character_varying checker_id
    uuid backtest_id
    timestamp_with_time_zone activated_at
    timestamp_with_time_zone created_at
  }
  rulesets {
    integer version PK
    ARRAY rule_ids
    timestamp_with_time_zone activated_at
    character_varying activated_by
    integer previous_version
    boolean active
  }
  rules ||--o{ backtests : has
```

## `intel`

```mermaid
erDiagram
  alembic_version {
    character_varying version_num PK
  }
  behaviour_profiles {
    uuid customer_id PK
    character_varying subject_id
    timestamp_with_time_zone computed_at
    bigint monthly_income_minor
    double_precision income_regularity
    bigint monthly_spend_minor
    double_precision savings_rate
    jsonb spend_by_category
    double_precision balance_trend
    bigint idle_balance_minor
    double_precision engagement_score
    jsonb product_interest
    character_varying segment_code
    integer health_score
    jsonb health_factors
    jsonb extras
  }
  clickstream_events {
    uuid event_id PK
    character_varying subject_id
    character_varying session_id
    character_varying event_name
    character_varying page
    character_varying element_id
    character_varying product_id
    character_varying recommendation_id
    jsonb properties
    character_varying device_type
    character_varying truncated_ip
    timestamp_with_time_zone occurred_at
    timestamp_with_time_zone received_at
  }
  consents {
    uuid id PK
    uuid customer_id
    character_varying purpose
    boolean granted
    character_varying notice_version
    timestamp_with_time_zone granted_at
    timestamp_with_time_zone withdrawn_at
  }
  customer_attributes {
    uuid customer_id PK
    character_varying subject_id
    character_varying auth_sub
    integer age
    character_varying age_band
    character_varying income_band
    character_varying employment_type
    integer city_tier
    timestamp_with_time_zone updated_at
  }
  customer_flags {
    uuid customer_id PK
    boolean open_fraud_case
    timestamp_with_time_zone updated_at
  }
  customer_products {
    uuid customer_id PK
    character_varying product_id PK
    timestamp_with_time_zone opened_at
    character_varying status
  }
  loan_applications {
    uuid id PK
    uuid customer_id
    character_varying product_id
    bigint amount_minor
    integer tenure_months
    integer rate_bps
    bigint emi_minor
    integer foir_bps
    jsonb eligibility
    character_varying status
    timestamp_with_time_zone submitted_at
  }
  outbox {
    uuid id PK
    character_varying stream
    character_varying event_type
    jsonb payload
    jsonb headers
    timestamp_with_time_zone created_at
    timestamp_with_time_zone published_at
    integer attempts
  }
  processed_events {
    uuid event_id PK
    character_varying consumer PK
    timestamp_with_time_zone processed_at
  }
  products {
    character_varying id PK
    character_varying family
    character_varying subtype
    character_varying name
    character_varying description
    integer risk_level
    integer rate_bps
    bigint min_amount_minor
    bigint max_amount_minor
    integer min_tenure_months
    integer max_tenure_months
    integer lock_in_months
    boolean tax_benefit
    jsonb eligibility
    character_varying status
  }
  recommendation_feedback {
    uuid id PK
    uuid recommendation_id
    uuid customer_id
    character_varying product_id
    character_varying type
    character_varying reason
    timestamp_with_time_zone occurred_at
  }
  recommendations {
    uuid id PK
    uuid customer_id
    character_varying product_id
    integer rank
    double_precision score
    jsonb reasons
    boolean personalised
    timestamp_with_time_zone generated_at
    timestamp_with_time_zone expires_at
  }
  risk_profiles {
    uuid id PK
    uuid customer_id
    jsonb answers
    integer score
    character_varying category
    timestamp_with_time_zone valid_until
    timestamp_with_time_zone created_at
  }
  segments {
    character_varying code PK
    character_varying name
    character_varying description
    jsonb centroid
    integer size
    character_varying model_version
    timestamp_with_time_zone computed_at
  }
  transfer_facts {
    uuid transfer_id PK
    uuid customer_id
    timestamp_with_time_zone initiated_at
    integer max_stage
    character_varying final_status
  }
  txn_facts {
    uuid txn_id PK
    uuid customer_id
    character_varying subject_id
    uuid account_id
    character_varying direction
    bigint amount_minor
    bigint balance_after_minor
    character_varying category
    character_varying merchant
    character_varying channel
    timestamp_with_time_zone occurred_at
  }
  products ||--o{ customer_products : has
```

## `assistant`

```mermaid
erDiagram
  conversations {
    uuid id PK
    uuid customer_id
    timestamp_with_time_zone started_at
    timestamp_with_time_zone last_message_at
    timestamp_with_time_zone retained_until
    character_varying title
    integer turns
    timestamp_with_time_zone deleted_at
  }
  eval_runs {
    uuid id PK
    timestamp_with_time_zone run_at
    character_varying provider
    character_varying model
    character_varying suite
    jsonb metrics
    boolean passed
  }
  feedback {
    uuid message_id PK
    character_varying rating
    character_varying comment
    timestamp_with_time_zone created_at
  }
  kb_chunks {
    uuid id PK
    character_varying doc_slug
    character_varying title
    integer chunk_index
    text content
    USER-DEFINED embedding
    character_varying embedder
  }
  messages {
    uuid id PK
    uuid conversation_id
    character_varying role
    text content_redacted
    jsonb tool_calls
    integer latency_ms
    integer tokens_in
    integer tokens_out
    character_varying model
    jsonb guardrail_flags
    jsonb citations
    character_varying category
    timestamp_with_time_zone created_at
  }
  messages ||--o{ feedback : has
  conversations ||--o{ messages : has
```

