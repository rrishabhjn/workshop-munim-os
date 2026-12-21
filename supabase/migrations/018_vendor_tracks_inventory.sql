-- =============================================================================
-- Workshop Munim OS — Evidence-Based Vendor Inventory Tracking Flag
-- File: supabase/migrations/018_vendor_tracks_inventory.sql
--
-- Security & Architecture Invariants Enforced:
--   1. Idempotent DDL (ADD COLUMN IF NOT EXISTS / CREATE INDEX IF NOT EXISTS)
--   2. Zero rigid Postgres ENUM types, zero SECURITY DEFINER functions
--   3. Evidence-based seed ONLY: sets tracks_inventory = TRUE solely for vendors
--      with recorded inventory_movements or completed inventory_load goals
--      (regular or opening stock). Does NOT mark plywood/board/hardware vendors
--      that have zero recorded inventory lists.
-- =============================================================================

ALTER TABLE public.vendors
    ADD COLUMN IF NOT EXISTS tracks_inventory BOOLEAN NOT NULL DEFAULT FALSE;

CREATE INDEX IF NOT EXISTS idx_vendors_tracks_inventory
    ON public.vendors (id)
    WHERE tracks_inventory = TRUE;

UPDATE public.vendors v
SET tracks_inventory = TRUE
WHERE v.tracks_inventory = FALSE
  AND (
      EXISTS (
          SELECT 1
          FROM public.inventory_movements m
          WHERE m.is_undone IS NOT TRUE
            AND m.movement_type IN ('stock_load', 'direct_order_receipt', 'opening_balance')
            AND m.vendor_id = v.id
      )
      OR EXISTS (
          SELECT 1
          FROM public.inventory_movements m
          WHERE m.is_undone IS NOT TRUE
            AND m.vendor_id IS NULL
            AND m.movement_type IN ('stock_load', 'direct_order_receipt', 'opening_balance')
            AND (
                btrim(regexp_replace(regexp_replace(lower(coalesce(m.metadata->>'opening_supplier_name', '') || ' ' || coalesce(m.notes, '')), '\y(private\s+limited|pvt\.?\s*ltd\.?)\y', 'pvt ltd', 'g'), '[^a-z0-9]+', ' ', 'g'))
                LIKE '%' || btrim(regexp_replace(regexp_replace(lower(v.canonical_name), '\y(private\s+limited|pvt\.?\s*ltd\.?)\y', 'pvt ltd', 'g'), '[^a-z0-9]+', ' ', 'g')) || '%'
                OR EXISTS (
                    SELECT 1
                    FROM unnest(coalesce(v.aliases, ARRAY[]::text[])) AS al(raw_alias)
                    WHERE length(btrim(al.raw_alias)) >= 4
                      AND (coalesce(m.metadata->>'opening_supplier_name', '') || ' ' || coalesce(m.notes, ''))
                          ILIKE '%' || btrim(al.raw_alias) || '%'
                )
            )
      )
      OR EXISTS (
          SELECT 1
          FROM public.agent_goals g
          WHERE g.goal_type = 'inventory_load'
            AND g.status = 'completed'
            AND (
                btrim(regexp_replace(regexp_replace(lower(coalesce(g.collected_slots->>'party_name', g.collected_slots->>'supplier_name', '')), '\y(private\s+limited|pvt\.?\s*ltd\.?)\y', 'pvt ltd', 'g'), '[^a-z0-9]+', ' ', 'g'))
                = btrim(regexp_replace(regexp_replace(lower(v.canonical_name), '\y(private\s+limited|pvt\.?\s*ltd\.?)\y', 'pvt ltd', 'g'), '[^a-z0-9]+', ' ', 'g'))
                OR EXISTS (
                    SELECT 1
                    FROM unnest(coalesce(v.aliases, ARRAY[]::text[])) AS al(raw_alias)
                    WHERE length(btrim(al.raw_alias)) >= 4
                      AND coalesce(g.collected_slots->>'party_name', g.collected_slots->>'supplier_name', '')
                          ILIKE '%' || btrim(al.raw_alias) || '%'
                )
            )
      )
  );
