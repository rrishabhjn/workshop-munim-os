-- =============================================================================
-- Workshop Munim OS — P0 Data Integrity, Atomic RPCs, Undo Locking & RLS Lockdown
-- File: supabase/migrations/016_p0_data_integrity.sql
-- Security & Architecture Invariants Enforced:
--   1. Zero rigid Postgres ENUMs; zero SECURITY DEFINER functions (all SECURITY INVOKER)
--   2. Zero auth.role() or user_metadata references
--   3. Idempotent DDL (pg_constraint checks, CREATE OR REPLACE FUNCTION, IF EXISTS drops)
--   4. Service-role-only execution on internal RPCs; deny-all RLS for browser/anon JWTs
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. P0-3: Add 'undoing' lock status to agent_goals.status CHECK constraint
-- -----------------------------------------------------------------------------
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
        IF con.def ILIKE '%gathering_info%' AND con.def ILIKE '%awaiting_confirmation%' THEN
            EXECUTE format('ALTER TABLE public.agent_goals DROP CONSTRAINT IF EXISTS %I', con.conname);
        END IF;
    END LOOP;
END
$$;

ALTER TABLE public.agent_goals
    ADD CONSTRAINT agent_goals_status_check
    CHECK (status IN (
        'gathering_info',
        'awaiting_confirmation',
        'executing',
        'undoing',
        'needs_error_fix',
        'parked_for_clerk',
        'completed',
        'undone',
        'discarded'
    ));

-- -----------------------------------------------------------------------------
-- 2. P0-1: Atomic Row-Locked Inventory Stock & Movement RPC
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.apply_inventory_stock_movement(
    p_sku_id UUID,
    p_mode TEXT,
    p_qty_delta NUMERIC DEFAULT 0,
    p_unit_rate NUMERIC DEFAULT NULL,
    p_target_qty NUMERIC DEFAULT NULL,
    p_target_avg NUMERIC DEFAULT NULL,
    p_target_last NUMERIC DEFAULT NULL,
    p_movement JSONB DEFAULT NULL
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
AS $$
DECLARE
    v_sku RECORD;
    v_old_qty NUMERIC(12,2);
    v_old_avg NUMERIC(12,2);
    v_old_last NUMERIC(12,2);
    v_new_qty NUMERIC(12,2);
    v_new_avg NUMERIC(12,2);
    v_new_last NUMERIC(12,2);
    v_before_sku JSONB;
    v_after_sku JSONB;
    v_add NUMERIC(12,2);
    v_rate NUMERIC(12,2);
    v_req NUMERIC(12,2);
    v_target NUMERIC(12,2);
    v_delta NUMERIC(12,2) := 0.00;
    v_line_tot NUMERIC(12,2);
    v_issue_cost NUMERIC(12,2) := 0.00;
    v_rate_used NUMERIC(12,2) := NULL;
    v_prior_qty NUMERIC(12,2);
    v_denom NUMERIC(12,2);
    v_mov_row JSONB := NULL;
    v_meta JSONB;
    v_snap JSONB;
    v_ins_id UUID;
    v_ins_batch UUID;
    v_ins_delta NUMERIC(12,2);
    v_ins_rate NUMERIC(12,2);
    v_ins_tot NUMERIC(12,2);
BEGIN
    SELECT id, name, category, unit, on_hand_qty, avg_unit_cost_inr, last_purchase_rate_inr
    INTO v_sku
    FROM public.inventory_items
    WHERE id = p_sku_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('ok', false, 'code', 'sku_not_found');
    END IF;

    v_old_qty := ROUND(COALESCE(v_sku.on_hand_qty, 0.00), 2);
    v_old_avg := ROUND(COALESCE(v_sku.avg_unit_cost_inr, 0.00), 2);
    v_old_last := ROUND(COALESCE(v_sku.last_purchase_rate_inr, 0.00), 2);
    v_before_sku := jsonb_build_object(
        'on_hand_qty', v_old_qty,
        'avg_unit_cost_inr', v_old_avg,
        'last_purchase_rate_inr', v_old_last
    );

    IF p_mode = 'stock_load_priced' THEN
        v_add := ROUND(COALESCE(p_qty_delta, 0.00), 2);
        v_rate := ROUND(COALESCE(p_unit_rate, 0.00), 2);
        v_line_tot := ROUND(v_add * v_rate, 2);
        v_new_qty := GREATEST(ROUND(v_old_qty + v_add, 2), 0.00);
        IF v_new_qty <= 0.00 THEN
            v_new_avg := v_rate;
        ELSE
            v_new_avg := ROUND(((v_old_qty * v_old_avg) + v_line_tot) / v_new_qty, 2);
        END IF;
        v_new_last := v_rate;
        v_delta := v_add;
        v_rate_used := v_rate;
        v_issue_cost := v_line_tot;

    ELSIF p_mode = 'stock_load_rate_pending' THEN
        v_add := ROUND(COALESCE(p_qty_delta, 0.00), 2);
        v_new_qty := GREATEST(ROUND(v_old_qty + v_add, 2), 0.00);
        v_new_avg := v_old_avg;
        v_new_last := v_old_last;
        v_delta := v_add;

    ELSIF p_mode = 'attribute' THEN
        v_req := ROUND(ABS(COALESCE(p_qty_delta, 0.00)), 2);
        IF v_req <= 0.00 OR (v_old_qty - v_req) < -0.000001 THEN
            RETURN jsonb_build_object(
                'ok', false,
                'code', 'insufficient_stock',
                'available_qty', v_old_qty,
                'unit', v_sku.unit,
                'sku_name', v_sku.name
            );
        END IF;
        v_new_qty := GREATEST(ROUND(v_old_qty - v_req, 2), 0.00);
        IF v_new_qty = 0.00 THEN
            v_issue_cost := ROUND(v_old_qty * v_old_avg, 2);
            v_new_avg := 0.00;
        ELSE
            v_issue_cost := ROUND(v_req * v_old_avg, 2);
            v_new_avg := v_old_avg;
        END IF;
        v_new_last := v_old_last;
        v_delta := -v_req;
        v_rate_used := v_old_avg;

    ELSIF p_mode = 'count_adjust' THEN
        IF p_target_qty IS NOT NULL THEN
            v_target := GREATEST(ROUND(p_target_qty, 2), 0.00);
            v_delta := ROUND(v_target - v_old_qty, 2);
        ELSE
            v_delta := ROUND(COALESCE(p_qty_delta, 0.00), 2);
            v_target := GREATEST(ROUND(v_old_qty + v_delta, 2), 0.00);
        END IF;

        IF ABS(v_delta) < 0.000001 THEN
            RETURN jsonb_build_object(
                'ok', true,
                'unchanged', true,
                'before_sku', v_before_sku,
                'after_sku', v_before_sku,
                'delta_qty', 0.00,
                'issue_cost_inr', 0.00,
                'unit_rate_used', v_old_avg,
                'movement', NULL
            );
        END IF;

        IF v_delta < 0.00 THEN
            v_new_qty := v_target;
            IF v_new_qty = 0.00 THEN
                v_issue_cost := ROUND(v_old_qty * v_old_avg, 2);
                v_new_avg := 0.00;
            ELSE
                v_issue_cost := ROUND(ABS(v_delta) * v_old_avg, 2);
                v_new_avg := v_old_avg;
            END IF;
            v_rate_used := v_old_avg;
        ELSE
            v_rate_used := CASE WHEN v_old_avg > 0.00 THEN v_old_avg ELSE v_old_last END;
            v_issue_cost := ROUND(v_delta * v_rate_used, 2);
            v_new_qty := ROUND(v_old_qty + v_delta, 2);
            IF v_new_qty <= 0.00 THEN
                v_new_avg := v_rate_used;
            ELSE
                v_new_avg := ROUND(((v_old_qty * v_old_avg) + v_issue_cost) / v_new_qty, 2);
            END IF;
        END IF;
        v_new_last := v_old_last;

    ELSIF p_mode = 'rate_pending_price_only' THEN
        v_req := ROUND(ABS(COALESCE(p_qty_delta, 0.00)), 2);
        v_rate := ROUND(COALESCE(p_unit_rate, 0.00), 2);
        v_new_qty := v_old_qty;
        v_new_last := v_rate;
        IF v_old_qty <= 0.00 THEN
            v_new_avg := 0.00;
        ELSE
            v_prior_qty := GREATEST(ROUND(v_old_qty - v_req, 2), 0.00);
            v_denom := v_prior_qty + v_req;
            IF v_denom <= 0.00 THEN
                v_new_avg := v_rate;
            ELSE
                v_new_avg := ROUND(((v_prior_qty * v_old_avg) + ROUND(v_req * v_rate, 2)) / v_denom, 2);
            END IF;
        END IF;
        v_delta := 0.00;

    ELSIF p_mode = 'direct_set' THEN
        v_new_qty := GREATEST(ROUND(COALESCE(p_target_qty, v_old_qty), 2), 0.00);
        v_new_avg := GREATEST(ROUND(COALESCE(p_target_avg, v_old_avg), 2), 0.00);
        v_new_last := GREATEST(ROUND(COALESCE(p_target_last, v_old_last), 2), 0.00);
        v_delta := ROUND(v_new_qty - v_old_qty, 2);

    ELSE
        RETURN jsonb_build_object('ok', false, 'code', 'invalid_mode', 'mode', p_mode);
    END IF;

    UPDATE public.inventory_items
    SET
        on_hand_qty = v_new_qty,
        avg_unit_cost_inr = v_new_avg,
        last_purchase_rate_inr = v_new_last
    WHERE id = p_sku_id;

    v_after_sku := jsonb_build_object(
        'on_hand_qty', v_new_qty,
        'avg_unit_cost_inr', v_new_avg,
        'last_purchase_rate_inr', v_new_last
    );

    IF p_movement IS NOT NULL THEN
        v_meta := CASE
            WHEN jsonb_typeof(p_movement->'metadata') = 'object' THEN p_movement->'metadata'
            ELSE '{}'::jsonb
        END;
        v_snap := CASE
            WHEN jsonb_typeof(v_meta->'undo_snapshot') = 'object' THEN v_meta->'undo_snapshot'
            ELSE '{}'::jsonb
        END;
        v_snap := jsonb_set(v_snap, '{before_sku}', v_before_sku, TRUE);
        v_meta := jsonb_set(v_meta, '{undo_snapshot}', v_snap, TRUE);

        v_ins_id := COALESCE(NULLIF(p_movement->>'id', '')::UUID, gen_random_uuid());
        v_ins_batch := COALESCE(NULLIF(p_movement->>'batch_id', '')::UUID, gen_random_uuid());

        IF p_mode IN ('attribute', 'count_adjust') THEN
            v_ins_delta := v_delta;
            v_ins_rate := v_rate_used;
            v_ins_tot := v_issue_cost;
        ELSE
            v_ins_delta := ROUND(COALESCE((p_movement->>'qty_delta')::NUMERIC, v_delta, 0.00), 2);
            v_ins_rate := CASE
                WHEN p_movement ? 'unit_rate_inr' AND p_movement->>'unit_rate_inr' IS NOT NULL
                THEN ROUND((p_movement->>'unit_rate_inr')::NUMERIC, 2)
                ELSE NULL
            END;
            v_ins_tot := CASE
                WHEN p_movement ? 'total_inr' AND p_movement->>'total_inr' IS NOT NULL
                THEN ROUND((p_movement->>'total_inr')::NUMERIC, 2)
                ELSE NULL
            END;
        END IF;

        INSERT INTO public.inventory_movements (
            id,
            batch_id,
            inventory_item_id,
            movement_type,
            qty_delta,
            unit,
            unit_rate_inr,
            total_inr,
            settlement_mode,
            payment_account_id,
            vendor_id,
            invoice_no,
            project_id,
            item_id,
            item_material_id,
            material_label,
            category,
            zoho_sync_status,
            zoho_txn_type,
            zoho_txn_id,
            zoho_reference_number,
            actor_person_id,
            source_channel,
            notes,
            metadata
        )
        VALUES (
            v_ins_id,
            v_ins_batch,
            COALESCE(NULLIF(p_movement->>'inventory_item_id', '')::UUID, p_sku_id),
            COALESCE(NULLIF(p_movement->>'movement_type', ''), 'stock_load'),
            v_ins_delta,
            COALESCE(NULLIF(p_movement->>'unit', ''), v_sku.unit),
            v_ins_rate,
            v_ins_tot,
            COALESCE(NULLIF(p_movement->>'settlement_mode', ''), 'manual'),
            NULLIF(p_movement->>'payment_account_id', '')::UUID,
            NULLIF(p_movement->>'vendor_id', '')::UUID,
            NULLIF(p_movement->>'invoice_no', ''),
            NULLIF(p_movement->>'project_id', '')::UUID,
            NULLIF(p_movement->>'item_id', '')::UUID,
            NULLIF(p_movement->>'item_material_id', '')::UUID,
            COALESCE(NULLIF(p_movement->>'material_label', ''), v_sku.name),
            COALESCE(NULLIF(p_movement->>'category', ''), v_sku.category),
            COALESCE(NULLIF(p_movement->>'zoho_sync_status', ''), 'rate_pending'),
            NULLIF(p_movement->>'zoho_txn_type', ''),
            NULLIF(p_movement->>'zoho_txn_id', ''),
            NULLIF(p_movement->>'zoho_reference_number', ''),
            NULLIF(p_movement->>'actor_person_id', '')::UUID,
            COALESCE(NULLIF(p_movement->>'source_channel', ''), 'web'),
            NULLIF(p_movement->>'notes', ''),
            v_meta
        )
        RETURNING to_jsonb(inventory_movements.*) INTO v_mov_row;
    END IF;

    RETURN jsonb_build_object(
        'ok', true,
        'unchanged', false,
        'before_sku', v_before_sku,
        'after_sku', v_after_sku,
        'delta_qty', v_delta,
        'issue_cost_inr', COALESCE(v_issue_cost, 0.00),
        'unit_rate_used', v_rate_used,
        'movement', v_mov_row
    );
END;
$$;

-- -----------------------------------------------------------------------------
-- 3. P0-1 / P0-2: Atomic Row-Locked Project Financial Cache Adjustment RPC
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.adjust_project_financial_caches(
    p_project_id UUID,
    p_paid_delta NUMERIC DEFAULT 0,
    p_cost_delta NUMERIC DEFAULT 0,
    p_invoiced_delta NUMERIC DEFAULT 0,
    p_bills_delta NUMERIC DEFAULT 0,
    p_recompute_payment_stage BOOLEAN DEFAULT FALSE,
    p_effective_order_total NUMERIC DEFAULT 0,
    p_can_auto_complete BOOLEAN DEFAULT FALSE,
    p_advance_pipeline_if_early BOOLEAN DEFAULT FALSE,
    p_revert_pipeline_stage TEXT DEFAULT NULL,
    p_expected_pipeline_stage TEXT DEFAULT 'site_sizing_boq'
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
AS $$
DECLARE
    v_prj RECORD;
    v_old_paid NUMERIC(12,2);
    v_old_cost NUMERIC(12,2);
    v_old_inv NUMERIC(12,2);
    v_old_bills NUMERIC(12,2);
    v_new_paid NUMERIC(12,2);
    v_new_cost NUMERIC(12,2);
    v_new_inv NUMERIC(12,2);
    v_new_bills NUMERIC(12,2);
    v_new_pstage TEXT;
    v_new_pipe TEXT;
    v_new_pipe_at TIMESTAMPTZ;
    v_pipe_advanced BOOLEAN := FALSE;
    v_pipe_reverted BOOLEAN := FALSE;
BEGIN
    SELECT
        id,
        paid_cache_inr,
        cost_cache_inr,
        zoho_invoiced_cache,
        zoho_bills_cache,
        payment_stage,
        pipeline_stage,
        pipeline_stage_at
    INTO v_prj
    FROM public.projects
    WHERE id = p_project_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('ok', false, 'code', 'project_not_found');
    END IF;

    v_old_paid := ROUND(COALESCE(v_prj.paid_cache_inr, 0.00), 2);
    v_old_cost := ROUND(COALESCE(v_prj.cost_cache_inr, 0.00), 2);
    v_old_inv := ROUND(COALESCE(v_prj.zoho_invoiced_cache, 0.00), 2);
    v_old_bills := ROUND(COALESCE(v_prj.zoho_bills_cache, 0.00), 2);

    v_new_paid := GREATEST(ROUND(v_old_paid + COALESCE(p_paid_delta, 0.00), 2), 0.00);
    v_new_cost := GREATEST(ROUND(v_old_cost + COALESCE(p_cost_delta, 0.00), 2), 0.00);
    v_new_inv := GREATEST(ROUND(v_old_inv + COALESCE(p_invoiced_delta, 0.00), 2), 0.00);
    v_new_bills := GREATEST(ROUND(v_old_bills + COALESCE(p_bills_delta, 0.00), 2), 0.00);

    v_new_pstage := v_prj.payment_stage;
    IF p_recompute_payment_stage THEN
        IF COALESCE(p_effective_order_total, 0.00) > 0.00
           AND v_new_paid >= ROUND(p_effective_order_total, 2)
           AND COALESCE(p_can_auto_complete, FALSE) THEN
            v_new_pstage := 'payment_complete';
        ELSIF v_new_paid <= 0.00 THEN
            v_new_pstage := 'advance_pending';
        ELSIF COALESCE(v_prj.payment_stage, '') IN ('', 'advance_pending')
              OR (v_prj.payment_stage = 'advance_in' AND v_old_paid <= 0.00) THEN
            v_new_pstage := 'advance_in';
        ELSE
            v_new_pstage := 'partial_paid';
        END IF;
    END IF;

    v_new_pipe := v_prj.pipeline_stage;
    v_new_pipe_at := v_prj.pipeline_stage_at;
    IF p_advance_pipeline_if_early
       AND v_prj.pipeline_stage IN ('lead', 'design', 'estimating', 'quoted_awaiting_advance') THEN
        v_new_pipe := 'site_sizing_boq';
        v_new_pipe_at := now();
        v_pipe_advanced := TRUE;
    ELSIF p_revert_pipeline_stage IS NOT NULL
          AND v_new_paid <= 0.00
          AND v_prj.pipeline_stage = COALESCE(p_expected_pipeline_stage, 'site_sizing_boq') THEN
        v_new_pipe := p_revert_pipeline_stage;
        v_new_pipe_at := now();
        v_pipe_reverted := TRUE;
    END IF;

    UPDATE public.projects
    SET
        paid_cache_inr = v_new_paid,
        cost_cache_inr = v_new_cost,
        zoho_invoiced_cache = v_new_inv,
        zoho_bills_cache = v_new_bills,
        payment_stage = v_new_pstage,
        pipeline_stage = v_new_pipe,
        pipeline_stage_at = v_new_pipe_at
    WHERE id = p_project_id;

    RETURN jsonb_build_object(
        'ok', true,
        'before', jsonb_build_object(
            'paid_cache_inr', v_old_paid,
            'cost_cache_inr', v_old_cost,
            'zoho_invoiced_cache', v_old_inv,
            'zoho_bills_cache', v_old_bills,
            'payment_stage', v_prj.payment_stage,
            'pipeline_stage', v_prj.pipeline_stage
        ),
        'after', jsonb_build_object(
            'paid_cache_inr', v_new_paid,
            'cost_cache_inr', v_new_cost,
            'zoho_invoiced_cache', v_new_inv,
            'zoho_bills_cache', v_new_bills,
            'payment_stage', v_new_pstage,
            'pipeline_stage', v_new_pipe
        ),
        'applied_deltas', jsonb_build_object(
            'paid_cache_inr', ROUND(v_new_paid - v_old_paid, 2),
            'cost_cache_inr', ROUND(v_new_cost - v_old_cost, 2),
            'zoho_invoiced_cache', ROUND(v_new_inv - v_old_inv, 2),
            'zoho_bills_cache', ROUND(v_new_bills - v_old_bills, 2)
        ),
        'pipeline_advanced', v_pipe_advanced,
        'pipeline_reverted', v_pipe_reverted
    );
END;
$$;

-- -----------------------------------------------------------------------------
-- 4. P0-4: Atomic Telegram Webhook Dedup + Inbox Buffer Ingest & Rollback RPCs
-- -----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.ingest_telegram_update(
    p_update_id BIGINT,
    p_chat_id BIGINT,
    p_user_id BIGINT DEFAULT NULL,
    p_insert_buffer BOOLEAN DEFAULT FALSE,
    p_domain_channel TEXT DEFAULT 'dm',
    p_message_id BIGINT DEFAULT NULL,
    p_reply_to_message_id BIGINT DEFAULT NULL,
    p_media_group_id TEXT DEFAULT NULL,
    p_raw_payload JSONB DEFAULT '{}'::jsonb
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
AS $$
DECLARE
    v_inserted BIGINT;
    v_buf_id UUID := NULL;
BEGIN
    INSERT INTO public.telegram_webhook_dedup (
        telegram_update_id,
        chat_id,
        user_id
    )
    VALUES (
        p_update_id,
        COALESCE(p_chat_id, 0),
        p_user_id
    )
    ON CONFLICT (telegram_update_id) DO NOTHING
    RETURNING telegram_update_id INTO v_inserted;

    IF v_inserted IS NULL THEN
        RETURN jsonb_build_object('ok', true, 'deduped', true, 'buffer_id', NULL);
    END IF;

    IF p_insert_buffer THEN
        INSERT INTO public.telegram_inbox_buffer (
            telegram_update_id,
            chat_id,
            user_id,
            domain_channel,
            message_id,
            reply_to_message_id,
            media_group_id,
            raw_payload,
            status
        )
        VALUES (
            p_update_id,
            p_chat_id,
            p_user_id,
            COALESCE(NULLIF(p_domain_channel, ''), 'dm'),
            p_message_id,
            p_reply_to_message_id,
            p_media_group_id,
            COALESCE(p_raw_payload, '{}'::jsonb),
            'buffered'
        )
        RETURNING id INTO v_buf_id;
    END IF;

    RETURN jsonb_build_object('ok', true, 'deduped', false, 'buffer_id', v_buf_id);
END;
$$;

CREATE OR REPLACE FUNCTION public.rollback_telegram_update(p_update_id BIGINT)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY INVOKER
AS $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM public.telegram_inbox_buffer
        WHERE telegram_update_id = p_update_id
          AND status <> 'buffered'
    ) THEN
        RETURN jsonb_build_object('ok', false, 'rolled_back', false, 'reason', 'already_claimed');
    END IF;

    DELETE FROM public.telegram_inbox_buffer
    WHERE telegram_update_id = p_update_id
      AND status = 'buffered';

    DELETE FROM public.telegram_webhook_dedup
    WHERE telegram_update_id = p_update_id;

    RETURN jsonb_build_object('ok', true, 'rolled_back', true);
END;
$$;

-- -----------------------------------------------------------------------------
-- 5. P0-6: Lock Down Direct Authenticated / Public Access Across All Public Tables
--    (Backend service_role remains unaffected; browser JWTs retain Auth-only login)
-- -----------------------------------------------------------------------------
DO $$
DECLARE
    tbl RECORD;
    pol RECORD;
BEGIN
    FOR tbl IN
        SELECT tablename
        FROM pg_tables
        WHERE schemaname = 'public'
    LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY;', tbl.tablename);
    END LOOP;

    FOR pol IN
        SELECT schemaname, tablename, policyname
        FROM pg_policies
        WHERE schemaname = 'public'
          AND ('authenticated' = ANY(roles) OR 'public' = ANY(roles))
    LOOP
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I;', pol.policyname, pol.tablename);
    END LOOP;
END
$$;

-- Restrict internal RPC execution strictly to service_role
REVOKE ALL ON FUNCTION public.apply_inventory_stock_movement(UUID, TEXT, NUMERIC, NUMERIC, NUMERIC, NUMERIC, NUMERIC, JSONB) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.apply_inventory_stock_movement(UUID, TEXT, NUMERIC, NUMERIC, NUMERIC, NUMERIC, NUMERIC, JSONB) TO service_role;

REVOKE ALL ON FUNCTION public.adjust_project_financial_caches(UUID, NUMERIC, NUMERIC, NUMERIC, NUMERIC, BOOLEAN, NUMERIC, BOOLEAN, BOOLEAN, TEXT, TEXT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.adjust_project_financial_caches(UUID, NUMERIC, NUMERIC, NUMERIC, NUMERIC, BOOLEAN, NUMERIC, BOOLEAN, BOOLEAN, TEXT, TEXT) TO service_role;

REVOKE ALL ON FUNCTION public.ingest_telegram_update(BIGINT, BIGINT, BIGINT, BOOLEAN, TEXT, BIGINT, BIGINT, TEXT, JSONB) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.ingest_telegram_update(BIGINT, BIGINT, BIGINT, BOOLEAN, TEXT, BIGINT, BIGINT, TEXT, JSONB) TO service_role;

REVOKE ALL ON FUNCTION public.rollback_telegram_update(BIGINT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.rollback_telegram_update(BIGINT) TO service_role;

REVOKE ALL ON FUNCTION public.try_lock_user_inbox(BIGINT, BIGINT) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.try_lock_user_inbox(BIGINT, BIGINT) TO service_role;
