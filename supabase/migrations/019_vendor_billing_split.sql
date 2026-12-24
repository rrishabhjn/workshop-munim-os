-- =============================================================================
-- Workshop Munim OS — Vendor Default Bill/Cash Split Ratio
-- File: supabase/migrations/019_vendor_billing_split.sql
--
-- Security & Architecture Invariants Enforced:
--   1. Idempotent DDL (ADD COLUMN IF NOT EXISTS)
--   2. Zero rigid Postgres ENUM types, zero SECURITY DEFINER functions
--   3. Preserves existing RLS on public.vendors unchanged
--   4. Stores Bill % (first number of "60/40" = 60% Bill / 40% Cash); 100 = full bill
-- =============================================================================

ALTER TABLE public.vendors
    ADD COLUMN IF NOT EXISTS default_bill_split_pct SMALLINT NOT NULL DEFAULT 100
        CHECK (default_bill_split_pct BETWEEN 1 AND 100);
