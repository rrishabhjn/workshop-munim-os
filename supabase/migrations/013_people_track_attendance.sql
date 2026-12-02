-- =============================================================================
-- Workshop Munim OS — Track Attendance Flag & Operator Filtering
-- File: supabase/migrations/013_people_track_attendance.sql
-- =============================================================================

ALTER TABLE public.people
    ADD COLUMN IF NOT EXISTS track_attendance BOOLEAN NOT NULL DEFAULT TRUE;

UPDATE public.people
SET track_attendance = FALSE
WHERE person_type IN ('operator', 'contractor_mistri');

UPDATE public.people
SET track_attendance = TRUE
WHERE lower(btrim(full_name)) IN ('kamlesh bhaiya', 'manu bhaiya');

UPDATE public.people AS p
SET hindi_name = v.hindi_name
FROM (
    VALUES
        ('Kamlesh Bhaiya', 'कमलेश भैया'),
        ('Manu Bhaiya', 'मनु भैया')
) AS v(full_name, hindi_name)
WHERE lower(btrim(p.full_name)) = lower(v.full_name)
  AND (p.hindi_name IS NULL OR btrim(p.hindi_name) = '');
