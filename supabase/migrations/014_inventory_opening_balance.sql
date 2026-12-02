-- =============================================================================
-- Workshop Munim OS — Opening Inventory Balance Staging & Dedicated Channel
-- File: supabase/migrations/014_inventory_opening_balance.sql
-- Security & Architecture Invariants Enforced:
--   1. Zero rigid Postgres ENUMs; zero SECURITY DEFINER functions
--   2. Idempotent DO $$ ... pg_constraint CHECK replacements
--   3. Preserves all existing domain/goal/movement statuses & types
-- =============================================================================

-- 1. Expand telegram_inbox_buffer.domain_channel CHECK to include 'inventory_opening'
DO $$
DECLARE
    con RECORD;
BEGIN
    FOR con IN
        SELECT conname, pg_get_constraintdef(oid) AS def
        FROM pg_constraint
        WHERE conrelid = 'public.telegram_inbox_buffer'::regclass
          AND contype = 'c'
    LOOP
        IF con.def ILIKE '%domain_channel%' THEN
            EXECUTE format('ALTER TABLE public.telegram_inbox_buffer DROP CONSTRAINT IF EXISTS %I', con.conname);
        END IF;
    END LOOP;
END
$$;

ALTER TABLE public.telegram_inbox_buffer
    ADD CONSTRAINT telegram_inbox_buffer_domain_channel_check
    CHECK (domain_channel IN ('production', 'munim', 'attendance', 'inventory_opening', 'dm'));

-- 2. Expand agent_goals.domain_scope CHECK to include 'inventory_opening'
DO $$
DECLARE
    con RECORD;
BEGIN
    FOR con IN
        SELECT conname, pg_get_constraintdef(oid) AS def
        FROM pg_constraint
        WHERE conrelid = 'public.agent_goals'::regclass
          AND contype = 'c'
    LOOP
        IF con.def ILIKE '%domain_scope%' THEN
            EXECUTE format('ALTER TABLE public.agent_goals DROP CONSTRAINT IF EXISTS %I', con.conname);
        END IF;
    END LOOP;
END
$$;

ALTER TABLE public.agent_goals
    ADD CONSTRAINT agent_goals_domain_scope_check
    CHECK (domain_scope IN ('production', 'inventory', 'inventory_opening', 'munim', 'attendance', 'shared'));

-- 3. Expand inventory_movements.settlement_mode & zoho_sync_status CHECKs
DO $$
DECLARE
    con RECORD;
BEGIN
    FOR con IN
        SELECT conname, pg_get_constraintdef(oid) AS def
        FROM pg_constraint
        WHERE conrelid = 'public.inventory_movements'::regclass
          AND contype = 'c'
    LOOP
        IF con.def ILIKE '%settlement_mode%' OR con.def ILIKE '%zoho_sync_status%' THEN
            EXECUTE format('ALTER TABLE public.inventory_movements DROP CONSTRAINT IF EXISTS %I', con.conname);
        END IF;
    END LOOP;
END
$$;

ALTER TABLE public.inventory_movements
    ADD CONSTRAINT inventory_movements_settlement_mode_check
    CHECK (settlement_mode IN (
        'paid_now',
        'vendor_udhaar',
        'manual',
        'opening_balance',
        'rate_pending',
        'attribution',
        'count_adjust'
    ));

ALTER TABLE public.inventory_movements
    ADD CONSTRAINT inventory_movements_zoho_sync_status_check
    CHECK (zoho_sync_status IN (
        'rate_pending',
        'opening_pending',
        'synced',
        'stubbed',
        'failed',
        'not_applicable'
    ));

-- 4. Partial index for fast pending Opening Balance aggregation & Zoho batch push
CREATE INDEX IF NOT EXISTS idx_inv_movements_opening_pending
    ON public.inventory_movements (zoho_sync_status, created_at DESC)
    WHERE zoho_sync_status = 'opening_pending' AND is_undone = FALSE;
