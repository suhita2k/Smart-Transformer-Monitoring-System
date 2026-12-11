BEGIN;

CREATE OR REPLACE FUNCTION public.verify_fault_event_atomically(
    p_event_id BIGINT,
    p_reviewed_by TEXT,
    p_verification_evidence JSONB
)
RETURNS JSONB
LANGUAGE plpgsql
VOLATILE
SECURITY INVOKER
SET search_path = ''
AS $function$
DECLARE
    v_event public.fault_events%ROWTYPE;
    v_updated public.fault_events%ROWTYPE;
BEGIN
    IF p_reviewed_by IS NULL OR pg_catalog.btrim(p_reviewed_by) = '' THEN
        RETURN pg_catalog.jsonb_build_object(
            'status', 'invalid_reviewer',
            'message', 'A reviewer identity is required.'
        );
    END IF;

    IF p_verification_evidence IS NULL
       OR pg_catalog.jsonb_typeof(p_verification_evidence)
            IS DISTINCT FROM 'object'
    THEN
        RETURN pg_catalog.jsonb_build_object(
            'status', 'invalid_evidence',
            'message', 'Verification evidence must be a JSON object.'
        );
    END IF;

    IF pg_catalog.jsonb_typeof(p_verification_evidence -> 'reason')
            IS DISTINCT FROM 'string'
       OR pg_catalog.btrim(p_verification_evidence ->> 'reason') = ''
    THEN
        RETURN pg_catalog.jsonb_build_object(
            'status', 'invalid_evidence',
            'message', 'Evidence must contain a non-empty reason.'
        );
    END IF;

    IF pg_catalog.jsonb_typeof(p_verification_evidence -> 'items')
            IS DISTINCT FROM 'array'
    THEN
        RETURN pg_catalog.jsonb_build_object(
            'status', 'invalid_evidence',
            'message', 'Evidence must contain an items array.'
        );
    END IF;

    IF pg_catalog.jsonb_array_length(p_verification_evidence -> 'items') = 0 THEN
        RETURN pg_catalog.jsonb_build_object(
            'status', 'invalid_evidence',
            'message', 'Evidence items must not be empty.'
        );
    END IF;

    -- This transaction-scoped key serializes all fault-event verifications.
    PERFORM pg_catalog.pg_advisory_xact_lock(734891, 1);

    SELECT event_row.*
    INTO v_event
    FROM public.fault_events AS event_row
    WHERE event_row.id = p_event_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RETURN pg_catalog.jsonb_build_object(
            'status', 'not_found',
            'message', 'Fault event not found.'
        );
    END IF;

    IF v_event.review_status IS DISTINCT FROM 'pending' THEN
        RETURN pg_catalog.jsonb_build_object(
            'status', 'not_pending',
            'message', 'Only pending events can be verified.'
        );
    END IF;

    IF v_event.end_time IS NULL OR v_event.end_time <= v_event.start_time THEN
        RETURN pg_catalog.jsonb_build_object(
            'status', 'invalid_interval',
            'message', 'The event must have a valid bounded interval.'
        );
    END IF;

    IF v_event.fault_type <> 'sensor_fault'
       AND NOT EXISTS (
           SELECT 1
           FROM public.sensor_readings AS reading
           WHERE reading.created_at >= v_event.start_time
             AND reading.created_at < v_event.end_time
       )
    THEN
        RETURN pg_catalog.jsonb_build_object(
            'status', 'no_sensor_readings',
            'message', 'No sensor readings exist in this event interval.'
        );
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.fault_events AS existing
        WHERE existing.id <> v_event.id
          AND existing.review_status = 'verified'
          AND existing.verified IS TRUE
          AND (
              (v_event.fault_type = 'normal' AND existing.fault_type <> 'normal')
              OR
              (v_event.fault_type <> 'normal' AND existing.fault_type = 'normal')
          )
          AND existing.end_time IS NOT NULL
          AND v_event.start_time < existing.end_time
          AND existing.start_time < v_event.end_time
    )
    THEN
        RETURN pg_catalog.jsonb_build_object(
            'status', 'overlap_conflict',
            'message', 'The interval overlaps a verified normal/fault event.'
        );
    END IF;

    UPDATE public.fault_events AS event_row
    SET verified = TRUE,
        review_status = 'verified',
        reviewed_by = p_reviewed_by,
        reviewed_at = pg_catalog.clock_timestamp(),
        verification_evidence = p_verification_evidence,
        rejection_reason = NULL
    WHERE event_row.id = v_event.id
      AND event_row.review_status = 'pending'
    RETURNING event_row.* INTO v_updated;

    IF NOT FOUND THEN
        RETURN pg_catalog.jsonb_build_object(
            'status', 'not_pending',
            'message', 'The event is no longer pending.'
        );
    END IF;

    RETURN pg_catalog.jsonb_build_object(
        'status', 'verified',
        'data', pg_catalog.to_jsonb(v_updated)
    );
END;
$function$;

REVOKE ALL
ON FUNCTION public.verify_fault_event_atomically(BIGINT, TEXT, JSONB)
FROM PUBLIC, anon, authenticated;

GRANT EXECUTE
ON FUNCTION public.verify_fault_event_atomically(BIGINT, TEXT, JSONB)
TO service_role;

COMMIT;
