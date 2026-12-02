-- =============================================================================
-- Workshop Munim OS — Worker Attendance Register & Site Labor COGS Module
-- File: supabase/migrations/011_attendance_and_site_labor.sql
--
-- Security & Architecture Invariants Enforced:
--   1. RLS enabled on EVERY new/existing table in public
--   2. Every UPDATE policy includes BOTH USING and WITH CHECK + matching SELECT
--   3. Policies use TO authenticated + active app_users & people role flag check
--   4. Zero rigid Postgres ENUM types; zero SECURITY DEFINER functions
--   5. NUMERIC(12,2) on all monetary columns + metadata JSONB NOT NULL DEFAULT '{}'
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. Dedicated Attendance Portal Flag on People (Strict RBAC Boundary)
-- -----------------------------------------------------------------------------
ALTER TABLE public.people
    ADD COLUMN IF NOT EXISTS can_login_attendance BOOLEAN NOT NULL DEFAULT FALSE;

UPDATE public.people
SET can_login_attendance = TRUE
WHERE can_login_munim = TRUE;

-- -----------------------------------------------------------------------------
-- 2. Attendance Register Photo Uploads (Draft -> Diff Review -> Commit)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.attendance_uploads (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    attendance_month TEXT NOT NULL CHECK (attendance_month ~ '^[0-9]{4}-[0-9]{2}$'),
    gcs_paths TEXT[] NOT NULL DEFAULT '{}'::text[],
    source_channel TEXT NOT NULL DEFAULT 'web'
        CHECK (source_channel IN ('web', 'telegram', 'system')),
    uploaded_by_person_id UUID REFERENCES public.people(id) ON DELETE SET NULL,
    scan_mode TEXT NOT NULL DEFAULT 'recent_3d'
        CHECK (scan_mode IN ('recent_3d', 'full_month')),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'committed', 'discarded')),
    parsed_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    diff_summary JSONB NOT NULL DEFAULT '{}'::jsonb,
    committed_at TIMESTAMPTZ,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_attendance_uploads_month_created
    ON public.attendance_uploads (attendance_month, created_at DESC);

DROP TRIGGER IF EXISTS trg_attendance_uploads_updated_at ON public.attendance_uploads;
CREATE TRIGGER trg_attendance_uploads_updated_at
    BEFORE UPDATE ON public.attendance_uploads
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- -----------------------------------------------------------------------------
-- 3. Monthly Attendance Locks (Owner/Munim Freeze After Payroll & COGS Close)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.attendance_month_locks (
    attendance_month TEXT PRIMARY KEY CHECK (attendance_month ~ '^[0-9]{4}-[0-9]{2}$'),
    locked_by_person_id UUID REFERENCES public.people(id) ON DELETE SET NULL,
    locked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    notes TEXT,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb
);

-- -----------------------------------------------------------------------------
-- 4. Site Labor COGS Allocations (1:1 With Non-Cash Zoho Contra-Expense Journals)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.labor_allocations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    batch_id UUID NOT NULL DEFAULT gen_random_uuid(),
    person_id UUID NOT NULL REFERENCES public.people(id) ON DELETE RESTRICT,
    project_id UUID NOT NULL REFERENCES public.projects(id) ON DELETE RESTRICT,
    allocation_date DATE NOT NULL,
    days NUMERIC(6,2) NOT NULL CHECK (days >= 0),
    extra_hours NUMERIC(6,2) NOT NULL DEFAULT 0.00,
    worked_minutes INTEGER NOT NULL DEFAULT 0 CHECK (worked_minutes >= 0),
    hourly_rate_inr NUMERIC(12,2) NOT NULL DEFAULT 0.00 CHECK (hourly_rate_inr >= 0),
    daily_rate_inr NUMERIC(12,2) NOT NULL DEFAULT 0.00 CHECK (daily_rate_inr >= 0),
    total_inr NUMERIC(12,2) NOT NULL CHECK (total_inr > 0),
    rate_source TEXT NOT NULL DEFAULT 'attendance_hourly'
        CHECK (rate_source IN (
            'attendance_hourly',
            'monthly_div_30',
            'one_time_rate',
            'manual_override'
        )),
    monthly_salary_snapshot_inr NUMERIC(12,2),
    attendance_row_ids UUID[] NOT NULL DEFAULT '{}'::uuid[],
    zoho_sync_status TEXT NOT NULL DEFAULT 'synced'
        CHECK (zoho_sync_status IN ('synced', 'stubbed', 'failed')),
    zoho_journal_id TEXT,
    zoho_reference_number TEXT UNIQUE,
    actor_person_id UUID REFERENCES public.people(id) ON DELETE SET NULL,
    source_channel TEXT NOT NULL DEFAULT 'web'
        CHECK (source_channel IN ('web', 'telegram', 'system')),
    notes TEXT,
    is_undone BOOLEAN NOT NULL DEFAULT FALSE,
    undone_at TIMESTAMPTZ,
    undone_by_person_id UUID REFERENCES public.people(id) ON DELETE SET NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_labor_allocations_date
    ON public.labor_allocations (allocation_date DESC);
CREATE INDEX IF NOT EXISTS idx_labor_allocations_batch
    ON public.labor_allocations (batch_id);
CREATE INDEX IF NOT EXISTS idx_labor_allocations_person_date
    ON public.labor_allocations (person_id, allocation_date)
    WHERE is_undone = FALSE;
CREATE INDEX IF NOT EXISTS idx_labor_allocations_project_date
    ON public.labor_allocations (project_id, allocation_date)
    WHERE is_undone = FALSE;

DROP TRIGGER IF EXISTS trg_labor_allocations_updated_at ON public.labor_allocations;
CREATE TRIGGER trg_labor_allocations_updated_at
    BEFORE UPDATE ON public.labor_allocations
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- -----------------------------------------------------------------------------
-- 5. Evolve worker_attendance for Daily Register Snapshots & Signed Extra Mins
-- -----------------------------------------------------------------------------
DO $$
DECLARE
    con RECORD;
BEGIN
    FOR con IN
        SELECT conname, pg_get_constraintdef(oid) AS def
        FROM pg_constraint
        WHERE conrelid = 'public.worker_attendance'::regclass
          AND contype = 'c'
    LOOP
        IF con.def ILIKE '%overtime_minutes%'
           OR con.def ILIKE '%attendance_status%'
           OR con.def ILIKE '%worked_minutes%' THEN
            EXECUTE format('ALTER TABLE public.worker_attendance DROP CONSTRAINT IF EXISTS %I', con.conname);
        END IF;
    END LOOP;
END
$$;

ALTER TABLE public.worker_attendance
    ALTER COLUMN worked_minutes DROP NOT NULL,
    ALTER COLUMN worked_minutes DROP DEFAULT;

ALTER TABLE public.worker_attendance
    ADD COLUMN IF NOT EXISTS start_time_local TIME,
    ADD COLUMN IF NOT EXISTS end_time_local TIME,
    ADD COLUMN IF NOT EXISTS lunch_minutes INTEGER NOT NULL DEFAULT 60 CHECK (lunch_minutes >= 0),
    ADD COLUMN IF NOT EXISTS extra_minutes INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS raw_cell_text TEXT,
    ADD COLUMN IF NOT EXISTS site_location TEXT NOT NULL DEFAULT 'factory',
    ADD COLUMN IF NOT EXISTS site_project_id UUID REFERENCES public.projects(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS attributed_allocation_id UUID REFERENCES public.labor_allocations(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS upload_id UUID REFERENCES public.attendance_uploads(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS edited_by_person_id UUID REFERENCES public.people(id) ON DELETE SET NULL;

ALTER TABLE public.worker_attendance
    ADD CONSTRAINT worker_attendance_worked_minutes_check
    CHECK (worked_minutes IS NULL OR worked_minutes >= 0);

ALTER TABLE public.worker_attendance
    ADD CONSTRAINT worker_attendance_status_check
    CHECK (attendance_status IN ('present', 'incomplete', 'absent', 'paid_holiday'));

CREATE INDEX IF NOT EXISTS idx_worker_attendance_site_date
    ON public.worker_attendance (work_date DESC, site_project_id)
    WHERE site_project_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_worker_attendance_attributed_alloc
    ON public.worker_attendance (attributed_allocation_id)
    WHERE attributed_allocation_id IS NOT NULL;

-- -----------------------------------------------------------------------------
-- 6. Expand agent_goals.goal_type CHECK Constraint (Preserves Inventory Types)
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
        IF con.def ILIKE '%goal_type%' THEN
            EXECUTE format('ALTER TABLE public.agent_goals DROP CONSTRAINT IF EXISTS %I', con.conname);
        END IF;
    END LOOP;
END
$$;

ALTER TABLE public.agent_goals
    ADD CONSTRAINT agent_goals_goal_type_check
    CHECK (goal_type IN (
        'new_lead',
        'stage_update',
        'assign_owner',
        'financial_txn',
        'supplier_bill',
        'float_transfer',
        'salary_advance',
        'entity_onboarding',
        'inventory_load',
        'inventory_attribution',
        'inventory_adjust',
        'site_labor',
        'query',
        'repair'
    ));

-- -----------------------------------------------------------------------------
-- 7. Defense-in-Depth Row Level Security (Role-Flag Isolated)
-- -----------------------------------------------------------------------------
ALTER TABLE public.attendance_uploads ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.attendance_month_locks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.labor_allocations ENABLE ROW LEVEL SECURITY;

-- Attendance-scoped tables (Attendance clerk OR Munim)
DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY['worker_attendance', 'attendance_uploads']
    LOOP
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', tbl || '_select', tbl);
        EXECUTE format($pol$
            CREATE POLICY %I ON public.%I
                FOR SELECT TO authenticated
                USING (
                    EXISTS (
                        SELECT 1
                        FROM public.app_users au
                        JOIN public.people p ON lower(p.email) = lower(au.email)
                        WHERE au.is_active = TRUE
                          AND p.is_active = TRUE
                          AND lower(au.email) = lower(coalesce(auth.jwt() ->> 'email', ''))
                          AND (p.can_login_attendance = TRUE OR p.can_login_munim = TRUE)
                    )
                )
        $pol$, tbl || '_select', tbl);

        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', tbl || '_insert', tbl);
        EXECUTE format($pol$
            CREATE POLICY %I ON public.%I
                FOR INSERT TO authenticated
                WITH CHECK (
                    EXISTS (
                        SELECT 1
                        FROM public.app_users au
                        JOIN public.people p ON lower(p.email) = lower(au.email)
                        WHERE au.is_active = TRUE
                          AND p.is_active = TRUE
                          AND lower(au.email) = lower(coalesce(auth.jwt() ->> 'email', ''))
                          AND (p.can_login_attendance = TRUE OR p.can_login_munim = TRUE)
                    )
                )
        $pol$, tbl || '_insert', tbl);

        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', tbl || '_update', tbl);
        EXECUTE format($pol$
            CREATE POLICY %I ON public.%I
                FOR UPDATE TO authenticated
                USING (
                    EXISTS (
                        SELECT 1
                        FROM public.app_users au
                        JOIN public.people p ON lower(p.email) = lower(au.email)
                        WHERE au.is_active = TRUE
                          AND p.is_active = TRUE
                          AND lower(au.email) = lower(coalesce(auth.jwt() ->> 'email', ''))
                          AND (p.can_login_attendance = TRUE OR p.can_login_munim = TRUE)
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
                          AND (p.can_login_attendance = TRUE OR p.can_login_munim = TRUE)
                    )
                )
        $pol$, tbl || '_update', tbl);
    END LOOP;
END
$$;

-- Non-recursive own-row policies on app_users & people (prevents 42P17 RLS recursion & salary leakage)
DROP POLICY IF EXISTS app_users_select ON public.app_users;
CREATE POLICY app_users_select ON public.app_users
    FOR SELECT TO authenticated
    USING (
        is_active = TRUE
        AND lower(email) = lower(coalesce(auth.jwt() ->> 'email', ''))
    );

DROP POLICY IF EXISTS people_select ON public.people;
CREATE POLICY people_select ON public.people
    FOR SELECT TO authenticated
    USING (
        is_active = TRUE
        AND lower(email) = lower(coalesce(auth.jwt() ->> 'email', ''))
    );

DROP POLICY IF EXISTS people_insert ON public.people;
CREATE POLICY people_insert ON public.people
    FOR INSERT TO authenticated
    WITH CHECK (
        EXISTS (
            SELECT 1 FROM public.app_users au
            WHERE au.is_active = TRUE
              AND lower(au.email) = lower(coalesce(auth.jwt() ->> 'email', ''))
        )
        AND FALSE
    );

DROP POLICY IF EXISTS people_update ON public.people;
CREATE POLICY people_update ON public.people
    FOR UPDATE TO authenticated
    USING (
        is_active = TRUE
        AND lower(email) = lower(coalesce(auth.jwt() ->> 'email', ''))
        AND can_login_munim = TRUE
    )
    WITH CHECK (
        is_active = TRUE
        AND lower(email) = lower(coalesce(auth.jwt() ->> 'email', ''))
        AND can_login_munim = TRUE
    );

-- Month lock policies: Attendance + Munim can read; only Munim can lock/update/unlock (delete)
DROP POLICY IF EXISTS attendance_month_locks_select ON public.attendance_month_locks;
CREATE POLICY attendance_month_locks_select ON public.attendance_month_locks
    FOR SELECT TO authenticated
    USING (
        EXISTS (
            SELECT 1
            FROM public.app_users au
            JOIN public.people p ON lower(p.email) = lower(au.email)
            WHERE au.is_active = TRUE
              AND p.is_active = TRUE
              AND lower(au.email) = lower(coalesce(auth.jwt() ->> 'email', ''))
              AND (p.can_login_attendance = TRUE OR p.can_login_munim = TRUE)
        )
    );

DROP POLICY IF EXISTS attendance_month_locks_insert ON public.attendance_month_locks;
CREATE POLICY attendance_month_locks_insert ON public.attendance_month_locks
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

DROP POLICY IF EXISTS attendance_month_locks_update ON public.attendance_month_locks;
CREATE POLICY attendance_month_locks_update ON public.attendance_month_locks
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

DROP POLICY IF EXISTS attendance_month_locks_delete ON public.attendance_month_locks;
CREATE POLICY attendance_month_locks_delete ON public.attendance_month_locks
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

-- Munim-only financial & payroll tables (Strictly blocked for Attendance-only & Prod-only)
DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'labor_allocations',
        'payment_accounts',
        'cash_ledger',
        'monthly_fnf_sheets',
        'worker_payroll_entries',
        'historical_archive',
        'vendors'
    ]
    LOOP
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', tbl || '_select', tbl);
        EXECUTE format($pol$
            CREATE POLICY %I ON public.%I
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
                )
        $pol$, tbl || '_select', tbl);

        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', tbl || '_insert', tbl);
        EXECUTE format($pol$
            CREATE POLICY %I ON public.%I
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
                )
        $pol$, tbl || '_insert', tbl);

        IF tbl <> 'historical_archive' THEN
            EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', tbl || '_update', tbl);
            EXECUTE format($pol$
                CREATE POLICY %I ON public.%I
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
                    )
            $pol$, tbl || '_update', tbl);
        END IF;
    END LOOP;
END
$$;

-- Production & Inventory tables (Production OR Munim; blocked for Attendance-only clerk)
DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'projects',
        'project_items',
        'item_materials',
        'inventory_items',
        'inventory_movements',
        'customers',
        'stage_events',
        'agent_goals'
    ]
    LOOP
        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', tbl || '_select', tbl);
        EXECUTE format($pol$
            CREATE POLICY %I ON public.%I
                FOR SELECT TO authenticated
                USING (
                    EXISTS (
                        SELECT 1
                        FROM public.app_users au
                        JOIN public.people p ON lower(p.email) = lower(au.email)
                        WHERE au.is_active = TRUE
                          AND p.is_active = TRUE
                          AND lower(au.email) = lower(coalesce(auth.jwt() ->> 'email', ''))
                          AND (p.can_login_prod = TRUE OR p.can_login_munim = TRUE)
                    )
                )
        $pol$, tbl || '_select', tbl);

        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', tbl || '_insert', tbl);
        EXECUTE format($pol$
            CREATE POLICY %I ON public.%I
                FOR INSERT TO authenticated
                WITH CHECK (
                    EXISTS (
                        SELECT 1
                        FROM public.app_users au
                        JOIN public.people p ON lower(p.email) = lower(au.email)
                        WHERE au.is_active = TRUE
                          AND p.is_active = TRUE
                          AND lower(au.email) = lower(coalesce(auth.jwt() ->> 'email', ''))
                          AND (p.can_login_prod = TRUE OR p.can_login_munim = TRUE)
                    )
                )
        $pol$, tbl || '_insert', tbl);

        EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', tbl || '_update', tbl);
        EXECUTE format($pol$
            CREATE POLICY %I ON public.%I
                FOR UPDATE TO authenticated
                USING (
                    EXISTS (
                        SELECT 1
                        FROM public.app_users au
                        JOIN public.people p ON lower(p.email) = lower(au.email)
                        WHERE au.is_active = TRUE
                          AND p.is_active = TRUE
                          AND lower(au.email) = lower(coalesce(auth.jwt() ->> 'email', ''))
                          AND (p.can_login_prod = TRUE OR p.can_login_munim = TRUE)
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
                          AND (p.can_login_prod = TRUE OR p.can_login_munim = TRUE)
                    )
                )
        $pol$, tbl || '_update', tbl);
    END LOOP;
END
$$;
