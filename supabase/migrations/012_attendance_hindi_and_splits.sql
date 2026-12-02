-- =============================================================================
-- Workshop Munim OS — Attendance Hindi Names & Optional Split-Location Days
-- File: supabase/migrations/012_attendance_hindi_and_splits.sql
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. Dedicated Hindi Display Name on People (Used across Attendance & OCR)
-- -----------------------------------------------------------------------------
ALTER TABLE public.people
    ADD COLUMN IF NOT EXISTS hindi_name TEXT;

UPDATE public.people AS p
SET hindi_name = v.hindi_name
FROM (
    VALUES
        ('Arvind Ji', 'अरविंद जी'),
        ('Bhupender', 'भूपेन्द्र'),
        ('Bhupender Dad', 'भूपेन्द्र पापा'),
        ('Brijesh Ji', 'बृजेश जी'),
        ('Cook', 'कुक'),
        ('Devilal Ji', 'देवीलाल जी'),
        ('Iliyas', 'इलीयास'),
        ('Jeetu', 'जितेन्द्र जी'),
        ('Kannu', 'कन्नू'),
        ('Lala Ji', 'लाला जी'),
        ('Lalit Ji', 'ललित जी'),
        ('Mukesh Khati', 'मुकेश खाती'),
        ('Mukesh Sharma', 'मुकेश शर्मा'),
        ('Narender Ji', 'नरेन्द्र जी'),
        ('Prakash Ji', 'प्रकाश जी'),
        ('Rajan', 'राजन'),
        ('Rajesh Ji', 'राजेश जी'),
        ('Shahrukh', 'शाहरुख')
) AS v(full_name, hindi_name)
WHERE lower(btrim(p.full_name)) = lower(v.full_name)
  AND (p.hindi_name IS NULL OR btrim(p.hindi_name) = '');

-- -----------------------------------------------------------------------------
-- 2. Optional Split-Location Hours Array on worker_attendance
-- -----------------------------------------------------------------------------
ALTER TABLE public.worker_attendance
    ADD COLUMN IF NOT EXISTS location_splits JSONB NOT NULL DEFAULT '[]'::jsonb;
