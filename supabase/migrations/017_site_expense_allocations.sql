-- =============================================================================
-- Workshop Munim OS — Per-Site Expense Attribution & Canonical 5-Bucket P&L
-- File: supabase/migrations/017_site_expense_allocations.sql
--
-- Security & Architecture Invariants Enforced:
--   1. RLS enabled on public.expense_allocations
--   2. Strictly Munim-only policies (can_login_munim = TRUE) TO authenticated
--      with active app_users & people check; UPDATE includes USING + WITH CHECK
--   3. View v_project_pnl defined strictly WITH (security_invoker = true)
--   4. Zero rigid Postgres ENUM types; zero SECURITY DEFINER functions
--   5. NUMERIC(12,2) on all monetary columns + metadata JSONB NOT NULL DEFAULT '{}'
--   6. Idempotent DDL (IF NOT EXISTS / DROP POLICY IF EXISTS)
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. Canonical Site Expense Allocations & Overhead Dismissals
--    Symmetric with labor_allocations & inventory_movements:
--      - direct_site        : upfront tagged Zoho expense/bill or zoho_sync backfill
--      - pool_reclass       : carved out of a named Vendor/Contractor Running Pool
--      - expense_reclass    : split/tagged from an unnamed one-off expense/bill
--      - overhead_dismissal : marked as Workshop Overhead (no Zoho journal)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.expense_allocations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    batch_id UUID NOT NULL DEFAULT gen_random_uuid(),
    allocation_kind TEXT NOT NULL
        CHECK (allocation_kind IN (
            'direct_site',
            'pool_reclass',
            'expense_reclass',
            'overhead_dismissal'
        )),
    project_id UUID REFERENCES public.projects(id) ON DELETE RESTRICT,
    vendor_id UUID REFERENCES public.vendors(id) ON DELETE SET NULL,
    party_name TEXT,
    cost_bucket TEXT NOT NULL
        CHECK (cost_bucket IN (
            'materials',
            'subcontractor',
            'transport',
            'site_other',
            'overhead'
        )),
    allocation_date DATE NOT NULL,
    amount_inr NUMERIC(12,2) NOT NULL CHECK (amount_inr > 0),
    zoho_source_type TEXT
        CHECK (zoho_source_type IS NULL OR zoho_source_type IN ('expense', 'bill', 'banktransaction')),
    zoho_source_id TEXT,
    zoho_journal_id TEXT,
    zoho_sync_status TEXT NOT NULL DEFAULT 'synced'
        CHECK (zoho_sync_status IN ('synced', 'stubbed', 'failed', 'not_applicable')),
    zoho_reference_number TEXT UNIQUE,
    actor_person_id UUID REFERENCES public.people(id) ON DELETE SET NULL,
    source_channel TEXT NOT NULL DEFAULT 'web'
        CHECK (source_channel IN ('web', 'telegram', 'system', 'zoho_sync')),
    notes TEXT,
    is_undone BOOLEAN NOT NULL DEFAULT FALSE,
    undone_at TIMESTAMPTZ,
    undone_by_person_id UUID REFERENCES public.people(id) ON DELETE SET NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT expense_allocations_project_overhead_check
        CHECK (
            (allocation_kind = 'overhead_dismissal' AND project_id IS NULL AND cost_bucket = 'overhead')
            OR (allocation_kind <> 'overhead_dismissal' AND project_id IS NOT NULL AND cost_bucket <> 'overhead')
        )
);

CREATE INDEX IF NOT EXISTS idx_expense_allocations_date
    ON public.expense_allocations (allocation_date DESC);
CREATE INDEX IF NOT EXISTS idx_expense_allocations_batch
    ON public.expense_allocations (batch_id);
CREATE INDEX IF NOT EXISTS idx_expense_allocations_project_active
    ON public.expense_allocations (project_id, allocation_date DESC)
    WHERE is_undone = FALSE AND project_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_expense_allocations_vendor_active
    ON public.expense_allocations (vendor_id, allocation_date DESC)
    WHERE is_undone = FALSE;
CREATE INDEX IF NOT EXISTS idx_expense_allocations_zoho_source_active
    ON public.expense_allocations (zoho_source_type, zoho_source_id)
    WHERE is_undone = FALSE AND zoho_source_id IS NOT NULL;

DROP TRIGGER IF EXISTS trg_expense_allocations_updated_at ON public.expense_allocations;
CREATE TRIGGER trg_expense_allocations_updated_at
    BEFORE UPDATE ON public.expense_allocations
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- -----------------------------------------------------------------------------
-- 2. Munim-Only Row Level Security (Matches labor_allocations Policy Pattern)
-- -----------------------------------------------------------------------------
ALTER TABLE public.expense_allocations ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS expense_allocations_select ON public.expense_allocations;
CREATE POLICY expense_allocations_select ON public.expense_allocations
    FOR SELECT TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.app_users au
            JOIN public.people p ON lower(p.email) = lower(au.email)
            WHERE au.is_active = TRUE
              AND p.is_active = TRUE
              AND lower(au.email) = lower(coalesce(auth.jwt() ->> 'email', ''))
              AND p.can_login_munim = TRUE
        )
    );

DROP POLICY IF EXISTS expense_allocations_insert ON public.expense_allocations;
CREATE POLICY expense_allocations_insert ON public.expense_allocations
    FOR INSERT TO authenticated
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.app_users au
            JOIN public.people p ON lower(p.email) = lower(au.email)
            WHERE au.is_active = TRUE
              AND p.is_active = TRUE
              AND lower(au.email) = lower(coalesce(auth.jwt() ->> 'email', ''))
              AND p.can_login_munim = TRUE
        )
    );

DROP POLICY IF EXISTS expense_allocations_update ON public.expense_allocations;
CREATE POLICY expense_allocations_update ON public.expense_allocations
    FOR UPDATE TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.app_users au
            JOIN public.people p ON lower(p.email) = lower(au.email)
            WHERE au.is_active = TRUE
              AND p.is_active = TRUE
              AND lower(au.email) = lower(coalesce(auth.jwt() ->> 'email', ''))
              AND p.can_login_munim = TRUE
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1
            FROM public.app_users au
            JOIN public.people p ON lower(p.email) = lower(au.email)
            WHERE au.is_active = TRUE
              AND p.is_active = TRUE
              AND lower(au.email) = lower(coalesce(auth.jwt() ->> 'email', ''))
              AND p.can_login_munim = TRUE
        )
    );

DROP POLICY IF EXISTS expense_allocations_delete ON public.expense_allocations;
CREATE POLICY expense_allocations_delete ON public.expense_allocations
    FOR DELETE TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.app_users au
            JOIN public.people p ON lower(p.email) = lower(au.email)
            WHERE au.is_active = TRUE
              AND p.is_active = TRUE
              AND lower(au.email) = lower(coalesce(auth.jwt() ->> 'email', ''))
              AND p.can_login_munim = TRUE
        )
    );

-- -----------------------------------------------------------------------------
-- 3. Recreate v_project_pnl With Canonical 5-Bucket Job Costing + Deal Margin
--    Preserves all 25 existing columns from 015_item_pricing_and_effective_receivables.sql
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW public.v_project_pnl
WITH (security_invoker = true) AS
WITH cash_agg AS (
    SELECT
        project_id,
        COALESCE(SUM(CASE WHEN direction = 'in' THEN amount_inr ELSE 0 END), 0.00)::NUMERIC(12,2) AS cash_in,
        COALESCE(SUM(CASE WHEN direction = 'out' THEN amount_inr ELSE 0 END), 0.00)::NUMERIC(12,2) AS cash_out
    FROM public.cash_ledger
    WHERE project_id IS NOT NULL
    GROUP BY project_id
),
item_pricing_agg AS (
    SELECT
        project_id,
        COUNT(*)::INTEGER AS total_items_count,
        COUNT(*) FILTER (WHERE unit_price_inr IS NOT NULL)::INTEGER AS priced_items_count,
        COALESCE(
            SUM(ROUND(COALESCE(quantity, 1.00) * unit_price_inr, 2)) FILTER (WHERE unit_price_inr IS NOT NULL),
            0.00
        )::NUMERIC(12,2) AS items_total_inr
    FROM public.project_items
    GROUP BY project_id
),
inv_cost_agg AS (
    SELECT
        project_id,
        COUNT(*)::INTEGER AS inv_cnt,
        COALESCE(SUM(total_inr), 0.00)::NUMERIC(12,2) AS inv_materials_inr
    FROM public.inventory_movements
    WHERE project_id IS NOT NULL
      AND is_undone = FALSE
      AND movement_type IN ('customer_attribution', 'direct_order_receipt')
    GROUP BY project_id
),
labor_cost_agg AS (
    SELECT
        project_id,
        COUNT(*)::INTEGER AS labor_cnt,
        COALESCE(SUM(total_inr), 0.00)::NUMERIC(12,2) AS labor_cogs_inr
    FROM public.labor_allocations
    WHERE is_undone = FALSE
    GROUP BY project_id
),
exp_cost_agg AS (
    SELECT
        project_id,
        COUNT(*)::INTEGER AS exp_cnt,
        COALESCE(SUM(amount_inr) FILTER (WHERE cost_bucket = 'materials'), 0.00)::NUMERIC(12,2) AS exp_materials_inr,
        COALESCE(SUM(amount_inr) FILTER (WHERE cost_bucket = 'subcontractor'), 0.00)::NUMERIC(12,2) AS exp_subcontractor_inr,
        COALESCE(SUM(amount_inr) FILTER (WHERE cost_bucket = 'transport'), 0.00)::NUMERIC(12,2) AS exp_transport_inr,
        COALESCE(SUM(amount_inr) FILTER (WHERE cost_bucket = 'site_other'), 0.00)::NUMERIC(12,2) AS exp_site_other_inr
    FROM public.expense_allocations
    WHERE is_undone = FALSE
      AND project_id IS NOT NULL
    GROUP BY project_id
),
canonical_parts AS (
    SELECT
        p.*,
        GREATEST(p.paid_cache_inr, p.zoho_invoiced_cache + COALESCE(c.cash_in, 0.00))::NUMERIC(12,2) AS rev_inr,
        COALESCE(c.cash_in, 0.00)::NUMERIC(12,2) AS legacy_cash_in,
        COALESCE(c.cash_out, 0.00)::NUMERIC(12,2) AS legacy_cash_out,
        COALESCE(ipa.total_items_count, 0)::INTEGER AS total_items_count,
        COALESCE(ipa.priced_items_count, 0)::INTEGER AS priced_items_count,
        COALESCE(ipa.items_total_inr, 0.00)::NUMERIC(12,2) AS items_total_inr,
        CASE
            WHEN COALESCE(p.quoted_total, 0.00) > 0 THEN p.quoted_total
            WHEN COALESCE(ipa.priced_items_count, 0) > 0 THEN COALESCE(ipa.items_total_inr, 0.00)
            ELSE 0.00
        END::NUMERIC(12,2) AS effective_order_total,
        CASE
            WHEN COALESCE(p.quoted_total, 0.00) > 0 THEN 'quoted'
            WHEN COALESCE(ipa.priced_items_count, 0) > 0 THEN 'items_sum'
            ELSE 'unset'
        END::TEXT AS order_total_source,
        (COALESCE(ica.inv_cnt, 0) + COALESCE(lca.labor_cnt, 0) + COALESCE(eca.exp_cnt, 0))::INTEGER AS canonical_cnt,
        (COALESCE(ica.inv_materials_inr, 0.00) + COALESCE(eca.exp_materials_inr, 0.00))::NUMERIC(12,2) AS materials_cost_inr,
        COALESCE(lca.labor_cogs_inr, 0.00)::NUMERIC(12,2) AS labor_cost_inr,
        COALESCE(eca.exp_subcontractor_inr, 0.00)::NUMERIC(12,2) AS subcontractor_cost_inr,
        COALESCE(eca.exp_transport_inr, 0.00)::NUMERIC(12,2) AS transport_cost_inr,
        COALESCE(eca.exp_site_other_inr, 0.00)::NUMERIC(12,2) AS site_other_cost_inr,
        (
            COALESCE(ica.inv_materials_inr, 0.00)
            + COALESCE(eca.exp_materials_inr, 0.00)
            + COALESCE(lca.labor_cogs_inr, 0.00)
            + COALESCE(eca.exp_subcontractor_inr, 0.00)
            + COALESCE(eca.exp_transport_inr, 0.00)
            + COALESCE(eca.exp_site_other_inr, 0.00)
            + COALESCE(c.cash_out, 0.00)
        )::NUMERIC(12,2) AS canonical_cost_inr
    FROM public.projects p
    LEFT JOIN cash_agg c ON c.project_id = p.id
    LEFT JOIN item_pricing_agg ipa ON ipa.project_id = p.id
    LEFT JOIN inv_cost_agg ica ON ica.project_id = p.id
    LEFT JOIN labor_cost_agg lca ON lca.project_id = p.id
    LEFT JOIN exp_cost_agg eca ON eca.project_id = p.id
),
effective_totals AS (
    SELECT
        cp.*,
        CASE
            WHEN cp.canonical_cnt > 0 THEN cp.canonical_cost_inr
            ELSE GREATEST(cp.cost_cache_inr, cp.zoho_bills_cache + cp.legacy_cash_out)
        END::NUMERIC(12,2) AS cost_inr
    FROM canonical_parts cp
)
SELECT
    et.id AS project_id,
    et.project_code,
    et.customer_name,
    et.status,
    et.promised_delivery_date,
    et.quoted_total,
    et.zoho_invoiced_cache AS formal_invoiced,
    et.legacy_cash_in AS cash_in,
    et.rev_inr AS total_revenue,
    et.zoho_bills_cache AS formal_bills,
    et.legacy_cash_out AS cash_out,
    et.cost_inr AS total_cost,
    (et.rev_inr - et.cost_inr)::NUMERIC(12,2) AS net_profit,
    CASE
        WHEN et.rev_inr > 0
        THEN ROUND(((et.rev_inr - et.cost_inr) / et.rev_inr) * 100.0, 2)
        ELSE 0.00
    END AS margin_pct,
    GREATEST(et.effective_order_total - et.rev_inr, 0.00)::NUMERIC(12,2) AS balance_pending,
    et.project_type,
    et.pipeline_stage,
    et.material_stage,
    et.payment_stage,
    et.zoho_tag_option_id,
    et.items_total_inr,
    et.effective_order_total,
    et.order_total_source,
    et.priced_items_count,
    et.total_items_count,
    et.materials_cost_inr,
    et.labor_cost_inr,
    et.subcontractor_cost_inr,
    et.transport_cost_inr,
    et.site_other_cost_inr,
    et.canonical_cost_inr,
    CASE
        WHEN et.effective_order_total > 0
        THEN (et.effective_order_total - et.cost_inr)
        ELSE 0.00
    END::NUMERIC(12,2) AS deal_margin_inr,
    CASE
        WHEN et.effective_order_total > 0
        THEN ROUND(((et.effective_order_total - et.cost_inr) / et.effective_order_total) * 100.0, 2)
        ELSE 0.00
    END AS deal_margin_pct,
    (et.rev_inr - et.cost_inr)::NUMERIC(12,2) AS cash_position_inr
FROM effective_totals et;
