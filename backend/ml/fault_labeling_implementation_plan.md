# Human-Confirmed Fault Labeling Workflow

## Approved scope and decisions

This prototype adds authenticated fault-event labeling to the existing FastAPI
application and reuses the existing Supabase `public.fault_events` and
`public.sensor_readings` tables. It does not change sensor endpoints,
ESP32 firmware, calibration, or dashboard behavior.

- Categories: `normal`, `undervoltage`, `overvoltage`, `overcurrent`,
  `overtemperature`, `sensor_fault`.
- Severities: `Low`, `Medium`, `High`, `Critical`; `normal` must use `Low`.
- New events start as `review_status=pending` and `verified=false`.
- Only an explicit authorized operator action may verify or reject an event.
- The legacy `verified` flag remains and must be true exactly when
  `review_status=verified`.
- Reviewer identity, review time, verification evidence, and rejection reason
  use dedicated migration columns, not `notes`.
- Legacy rows without structured review evidence remain pending. The migration
  does not infer a review decision from a legacy `verified` value or free-text
  notes.
- Reading association uses the half-open interval
  `start_time <= sensor_readings.created_at < end_time`.

## API contract

Every endpoint below requires the configured backend-only bearer token. No
operator credential or Supabase key belongs in frontend code.

### Create a pending event

`POST /api/fault-events`

Request fields: `fault_type`, `severity`, timezone-aware `start_time`,
timezone-aware `end_time`, and optional bounded `notes`. The server sets
`verified=false`, `review_status=pending`, and clears all review metadata.
Client-supplied review fields are rejected. An event must have an end time
before it can be created for review.

### Retrieve events

`GET /api/fault-events`

Supports bounded `limit`/`offset`, category and review-status filters, and
optional timezone-aware start-time bounds. Results use stable ordering by
`start_time` and `id`.

### Associate actual sensor readings

`GET /api/fault-events/{event_id}/readings`

Returns paginated rows from `sensor_readings` with actual reading IDs and
timestamps. An open legacy event uses request time as a documented snapshot
cutoff. No sensor values are generated or modified.

### Verify an event

`POST /api/fault-events/{event_id}/verify`

Requires a non-empty human reason and at least one evidence item. The event
must be pending, have a valid bounded interval, and (except `sensor_fault`)
contain at least one actual sensor reading in that interval. The service checks
for overlap between verified normal intervals and verified fault intervals.
Only after these checks does it conditionally transition a pending row to
`review_status=verified`, set `verified=true`, and record reviewer, review time,
and structured evidence.

### Reject an event

`POST /api/fault-events/{event_id}/reject`

Requires a non-empty reason. It conditionally transitions a pending row to
`review_status=rejected`, keeps `verified=false`, and records reviewer, review
time, and rejection reason.

There is no automatic transition based on thresholds, outliers, or model
predictions. Normal intervals use the same explicit pending-and-human-review
workflow.

## Validation and error behavior

- Reject unknown categories, severities, extra request fields, blank review
  text, missing timezone offsets, and invalid or reversed intervals.
- Require `normal` events to use `Low` severity.
- Verification evidence is a bounded list of typed, non-empty descriptions;
  evidence is not fetched by the server.
- A caller cannot submit `verified`, `review_status`, reviewer identity, or
  review timestamps.
- Use `401` for missing/invalid bearer credentials, `503` when operator
  credentials are not configured or Supabase is unavailable, `404` for an
  unknown event, `409` for invalid review state or interval conflicts, and
  `422` for request validation errors.
- Review updates are conditional on `review_status=pending`, so concurrent
  review attempts on the same event cannot both succeed.

## Database migration

Apply `backend/migrations/001_fault_event_review.sql` manually to the existing
`public.fault_events` table before deploying the new routes. It adds
`review_status`, `reviewed_by`, `reviewed_at`, `verification_evidence` (JSONB),
and `rejection_reason`; backfills unreviewed legacy rows as pending; adds
category, severity, state-consistency, and interval constraints; and adds an
index for event listing. It does not create another table or alter
`sensor_readings`.

The migration has not been applied by this implementation. Back up the
database, inspect current constraints and legacy values, then run the SQL in
the Supabase SQL Editor. If an existing row violates the approved category,
severity, or interval rules, resolve it with the operator before adding the
constraints rather than weakening them silently.

## Security and operational risks

- Authentication is a single shared prototype bearer token plus a configured
  operator ID. It is not per-user identity, does not support revocation per
  operator, and should be replaced with a trusted identity provider for
  multi-user or production use. Configure the token only in
  `backend/.env`/the server environment; use at least 32 random characters.
- The Supabase service key remains backend-only. Keep `.env` ignored by Git,
  do not log credentials or evidence contents, and restrict network access to
  the API. CORS is not authorization.
- Conditional state updates prevent competing decisions on the same event.
  The overlap check and update are separate REST requests, so two operators
  could concurrently verify conflicting normal/fault intervals. A database
  transaction or exclusion/trigger design would be needed for a strict
  cross-event concurrency guarantee.
- The approved `verified` consistency check is enforced in the migration, but
  direct database writers with the service key can still make valid-looking
  review changes. Keep database credentials restricted and audit direct writes.
- Events may overlap when both are fault categories; the system does not
  choose a single label for such readings. Resolve ambiguous intervals with a
  human before using them for training.
- Authentication and API tests use an in-memory Supabase fake. They do not
  prove the migration or live Supabase permissions work; perform a manual
  staging verification after applying the SQL and configuring the token.

## Verification checklist

1. Run the backend test suite, including authorization, validation, creation,
   verify/reject transitions, and half-open reading association.
2. Apply the migration manually in a backed-up Supabase project and confirm
   constraints and new columns are present.
3. Configure `FAULT_OPERATOR_TOKEN` and `FAULT_OPERATOR_ID` in the backend
   environment without putting either value in source control.
4. With authorized operator evidence and actual sensor records, create a
   pending event, retrieve its associated readings, then explicitly verify or
   reject it. Confirm status and review metadata in Supabase.
5. Confirm the pre-existing `/`, `/health`, and sensor-data endpoints still
   behave as before.
