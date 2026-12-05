-- =============================================================================
-- Workshop Munim OS — Item Quantity & Pricing + Effective Order Receivables
-- File: supabase/migrations/015_item_pricing_and_effective_receivables.sql
-- Security & Architecture Invariants Enforced:
--   1. Zero rigid Postgres ENUMs; zero SECURITY DEFINER functions
--   2. View defined strictly WITH (security_invoker = true)
--   3. Idempotent DDL (IF NOT EXISTS / pg_constraint checks)
--   4. NUMERIC(10,2) for quantity; NUMERIC(12,2) for monetary columns
-- =============================================================================

-- 1. Add optional per-item quantity & unit price on project_items
ALTER TABLE public.project_items
    ADD COLUMN IF NOT EXISTS quantity NUMERIC(10,2) NOT NULL DEFAULT 1.00,
    ADD COLUMN IF NOT EXISTS unit_price_inr NUMERIC(12,2);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.project_items'::regclass
          AND conname = 'project_items_quantity_positive_check'
    ) THEN
        ALTER TABLE public.project_items
            ADD CONSTRAINT project_items_quantity_positive_check
            CHECK (quantity > 0);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.project_items'::regclass
          AND conname = 'project_items_unit_price_nonneg_check'
    ) THEN
        ALTER TABLE public.project_items
            ADD CONSTRAINT project_items_unit_price_nonneg_check
            CHECK (unit_price_inr IS NULL OR unit_price_inr >= 0);
    END IF;
END
$$;

-- 2. Recreate v_project_pnl with per-order item-price sum fallback for receivables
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
effective_totals AS (
    SELECT
        p.*,
        GREATEST(p.paid_cache_inr, p.zoho_invoiced_cache + COALESCE(c.cash_in, 0.00))::NUMERIC(12,2) AS rev_inr,
        GREATEST(p.cost_cache_inr, p.zoho_bills_cache + COALESCE(c.cash_out, 0.00))::NUMERIC(12,2) AS cost_inr,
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
        END::TEXT AS order_total_source
    FROM public.projects p
    LEFT JOIN cash_agg c ON c.project_id = p.id
    LEFT JOIN item_pricing_agg ipa ON ipa.project_id = p.id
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
    et.total_items_count
FROM effective_totals et;
