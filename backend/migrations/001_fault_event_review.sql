-- Run the separate read-only preflight queries before applying this migration.
-- Execute the complete file once; do not run it statement-by-statement.

BEGIN;

DO $migration_guard$
BEGIN
    IF to_regclass('public.fault_events') IS NULL THEN
        RAISE EXCEPTION 'public.fault_events does not exist.';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'fault_events'
          AND column_name = ANY (ARRAY[
              'review_status',
              'reviewed_by',
              'reviewed_at',
              'verification_evidence',
              'rejection_reason',
              'legacy_verified'
          ])
    ) THEN
        RAISE EXCEPTION
            'Fault-event review migration columns already exist; inspect migration state before proceeding.';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'public.fault_events'::regclass
          AND conname::text = ANY (ARRAY[
              'fault_events_fault_type_check',
              'fault_events_severity_check',
              'fault_events_normal_low_severity_check',
              'fault_events_review_status_check',
              'fault_events_verified_status_check',
              'fault_events_interval_check',
              'fault_events_verified_interval_check',
              'fault_events_review_metadata_check'
          ]::text[])
    ) THEN
        RAISE EXCEPTION
            'Fault-event review migration constraints already exist; inspect migration state before proceeding.';
    END IF;
END;
$migration_guard$;

ALTER TABLE public.fault_events
    ADD COLUMN review_status TEXT,
    ADD COLUMN reviewed_by TEXT,
    ADD COLUMN reviewed_at TIMESTAMPTZ,
    ADD COLUMN verification_evidence JSONB,
    ADD COLUMN rejection_reason TEXT,
    ADD COLUMN legacy_verified BOOLEAN;

-- Keep the old boolean for audit, but never treat it as human verification.
-- The original notes and all sensor_readings rows are left untouched.
UPDATE public.fault_events
SET legacy_verified = verified,
    review_status = 'pending',
    verified = FALSE
WHERE review_status IS NULL;

ALTER TABLE public.fault_events
    ALTER COLUMN review_status SET DEFAULT 'pending',
    ALTER COLUMN review_status SET NOT NULL;

COMMENT ON COLUMN public.fault_events.legacy_verified IS
    'Pre-migration verified value; retained for audit and not proof of human verification.';

DO $legacy_data_guard$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM public.fault_events
        WHERE fault_type IS NULL
           OR fault_type NOT IN (
               'normal',
               'undervoltage',
               'overvoltage',
               'overcurrent',
               'overtemperature',
               'sensor_fault'
           )
    ) THEN
        RAISE EXCEPTION
            'Invalid fault_type values exist; inspect the preflight query before adding constraints.';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.fault_events
        WHERE severity IS NULL
           OR severity NOT IN ('Low', 'Medium', 'High', 'Critical')
           OR (fault_type = 'normal' AND severity <> 'Low')
    ) THEN
        RAISE EXCEPTION
            'Invalid severity values exist; normal events must use Low.';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.fault_events
        WHERE start_time IS NULL
           OR (end_time IS NOT NULL AND end_time <= start_time)
    ) THEN
        RAISE EXCEPTION
            'Invalid event intervals exist; inspect the preflight query before adding constraints.';
    END IF;
END;
$legacy_data_guard$;

ALTER TABLE public.fault_events
    ADD CONSTRAINT fault_events_fault_type_check
        CHECK (fault_type IN (
            'normal',
            'undervoltage',
            'overvoltage',
            'overcurrent',
            'overtemperature',
            'sensor_fault'
        )),
    ADD CONSTRAINT fault_events_severity_check
        CHECK (severity IN ('Low', 'Medium', 'High', 'Critical')),
    ADD CONSTRAINT fault_events_normal_low_severity_check
        CHECK (fault_type <> 'normal' OR severity = 'Low'),
    ADD CONSTRAINT fault_events_review_status_check
        CHECK (review_status IN ('pending', 'verified', 'rejected')),
    ADD CONSTRAINT fault_events_verified_status_check
        CHECK (
            verified IS NOT NULL
            AND verified = (review_status = 'verified')
        ),
    ADD CONSTRAINT fault_events_interval_check
        CHECK (start_time IS NOT NULL AND (end_time IS NULL OR end_time > start_time)),
    ADD CONSTRAINT fault_events_verified_interval_check
        CHECK (review_status <> 'verified' OR end_time IS NOT NULL),
    ADD CONSTRAINT fault_events_review_metadata_check
        CHECK (
            CASE review_status
                WHEN 'pending' THEN
                    reviewed_by IS NULL
                    AND reviewed_at IS NULL
                    AND verification_evidence IS NULL
                    AND rejection_reason IS NULL
                WHEN 'verified' THEN
                    COALESCE(
                        verified IS TRUE
                        AND reviewed_by IS NOT NULL
                        AND btrim(reviewed_by) <> ''
                        AND reviewed_at IS NOT NULL
                        AND rejection_reason IS NULL
                        AND verification_evidence IS NOT NULL
                        AND jsonb_typeof(verification_evidence) = 'object'
                        AND COALESCE(
                            jsonb_typeof(verification_evidence -> 'reason') = 'string',
                            FALSE
                        )
                        AND COALESCE(
                            length(btrim(verification_evidence ->> 'reason')) > 0,
                            FALSE
                        )
                        AND CASE
                            WHEN jsonb_typeof(verification_evidence -> 'items') = 'array'
                                THEN jsonb_array_length(verification_evidence -> 'items') > 0
                            ELSE FALSE
                        END,
                        FALSE
                    )
                WHEN 'rejected' THEN
                    COALESCE(
                        verified IS FALSE
                        AND reviewed_by IS NOT NULL
                        AND btrim(reviewed_by) <> ''
                        AND reviewed_at IS NOT NULL
                        AND verification_evidence IS NULL
                        AND rejection_reason IS NOT NULL
                        AND btrim(rejection_reason) <> '',
                        FALSE
                    )
                ELSE FALSE
            END
        );

CREATE INDEX fault_events_review_status_start_time_id_idx
    ON public.fault_events (review_status, start_time DESC, id DESC);

COMMIT;
