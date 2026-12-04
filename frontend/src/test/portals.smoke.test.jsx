import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import AgentCommandBar from "../components/AgentCommandBar";
import AttendancePortal from "../components/AttendancePortal";
import InventoryPortal from "../components/InventoryPortal";
import MunimPortal from "../components/MunimPortal";
import OrderDetailDrawer from "../components/OrderDetailDrawer";

const mockApiFetch = vi.fn();

vi.mock("../lib/api", () => ({
  apiFetch: (...args) => mockApiFetch(...args),
  parseErrorMessage: (err, fallback = "Something went wrong.") =>
    err?.message || fallback,
}));

vi.mock("../lib/toast", () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
    info: vi.fn(),
    dismiss: vi.fn(),
  },
}));

const FIXTURE_INVENTORY_DATA = {
  me: { can_login_munim: true },
  kpis: {
    total_stock_value_inr: 125000,
    sku_count: 1,
    low_stock_count: 0,
    rate_pending_count: 0,
  },
  items: [
    {
      id: "sku-1",
      name: "18mm HDHMR Board",
      category: "ply_wood",
      category_label: "Ply / Wood",
      unit: "sheets",
      on_hand_qty: 12,
      min_stock_qty: 4,
      avg_unit_cost_inr: 1850,
      stock_value_inr: 22200,
      aliases: ["hdhmr"],
      is_low_stock: false,
      is_active: true,
    },
  ],
  to_buy: [
    {
      material_name: "Soft Close Hinges",
      category: "hardware",
      category_label: "Hardware",
      unit: "pcs",
      total_demand_qty: 20,
      in_stock_qty: 0,
      status: "needed",
      matched_sku: null,
      order_lines: [
        {
          item_material_id: "mat-1",
          project_id: "prj-1",
          project_code: "PRJ-41",
          customer_name: "Ambure Ji",
          item_name: "Kitchen",
          quantity: 20,
          status: "needed",
        },
      ],
    },
  ],
  movements: [
    {
      id: "mv-1",
      movement_type: "load_stock",
      material_label: "18mm HDHMR Board",
      category_label: "Ply / Wood",
      qty_delta: 12,
      unit: "sheets",
      unit_rate_inr: 1850,
      total_value_inr: 22200,
      zoho_sync_status: "synced",
      created_at: "2026-12-01T10:00:00Z",
    },
  ],
  opening_balance: {
    movement_count: 1,
    batch_count: 1,
    gross_loaded_inr: 15000,
    adjustments_inr: 0,
    net_opening_value_inr: 15000,
    sku_breakdown: [
      { sku_id: "sku-1", name: "18mm HDHMR Board", qty: 8, value_inr: 15000 },
    ],
  },
  categories: [
    { code: "ply_wood", label: "Ply / Wood" },
    { code: "hardware", label: "Hardware" },
  ],
  active_orders: [
    { id: "prj-1", project_code: "PRJ-41", customer_name: "Ambure Ji" },
  ],
  vendors: [
    { id: "v-1", canonical_name: "RP Wood", vendor_kind: "supplier" },
  ],
  payment_accounts: [
    { id: "pa-1", code: "cash_galla", display_name: "Cash Galla", is_active: true },
  ],
};

const IST_TODAY = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Asia/Kolkata",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
}).format(new Date());
const IST_MONTH = IST_TODAY.slice(0, 7);

const FIXTURE_ATTENDANCE_MONTH = {
  month: IST_MONTH,
  is_locked: false,
  workers: [
    {
      id: "w-1",
      full_name: "Prakash Ji",
      hindi_name: "प्रकाश जी",
      person_type: "salaried_karigar",
    },
  ],
  site_options: [{ id: "prj-1", label: "Ambure Ji (Jaipur)" }],
  rows: [
    {
      id: "att-1",
      person_id: "w-1",
      work_date: IST_TODAY,
      attendance_status: "present",
      start_time_local: "09:00",
      end_time_local: "18:00",
      lunch_minutes: 60,
      worked_minutes: 480,
      extra_minutes: 0,
      site_location: "factory",
      site_project_id: null,
      location_splits: [],
      is_attributed: false,
    },
  ],
  summary: [
    {
      person_id: "w-1",
      full_name: "Prakash Ji",
      hindi_name: "प्रकाश जी",
      days_present: 1,
      paid_holidays: 0,
      absent_days: 0,
      incomplete_days: 0,
      net_effective_days: 1.0,
      net_hours: 8.0,
      extra_hours_label: "0h",
      whatsapp_attendance_text: "*Prakash Ji* - 1 day",
    },
  ],
  recent_uploads: [],
};

const FIXTURE_MUNIM_DATA = {
  me: { person_id: "p-owner", display_name: "Shreyansh", can_login_munim: true },
  zoho_enabled: true,
  payment_accounts: [
    {
      id: "pa-cash",
      code: "cash_galla",
      display_name: "Shop Cash Galla",
      account_kind: "cash",
      current_balance_inr: 45000,
    },
    {
      id: "pa-axis",
      code: "axis",
      display_name: "Axis Bank",
      account_kind: "bank",
      current_balance_inr: 325000,
    },
  ],
  project_pnl: [
    {
      id: "prj-1",
      project_code: "PRJ-41",
      customer_name: "Ambure Ji",
      site_area_landmark: "Jaipur",
      quoted_total: 2300000,
      received_total: 300000,
      balance_pending: 2000000,
      cost_total: 120000,
    },
  ],
  customers: [
    {
      id: "c-1",
      full_name: "Ambure Ji",
      area_landmark: "Jaipur",
      phone: "9829000001",
      aliases: [],
    },
  ],
  vendors: [
    {
      id: "v-1",
      canonical_name: "RP Wood",
      vendor_kind: "supplier",
      specialty: "Plywood",
      aliases: [],
    },
  ],
  people: [
    {
      id: "w-1",
      full_name: "Prakash Ji",
      hindi_name: "प्रकाश जी",
      person_type: "salaried_karigar",
      monthly_salary_inr: 24000,
      role_tags: ["carpenter"],
      aliases: [],
      payout_aliases: [],
      can_login_prod: false,
      can_login_munim: false,
      can_login_attendance: false,
      track_attendance: true,
    },
  ],
  needs_info: [],
};

describe("Portal Split Smoke Tests", () => {
  beforeEach(() => {
    mockApiFetch.mockReset();
    mockApiFetch.mockImplementation(async (path) => {
      if (String(path).startsWith("/api/attendance/month")) {
        return FIXTURE_ATTENDANCE_MONTH;
      }
      if (String(path).startsWith("/api/munim/ledger")) {
        return { transactions: [], zoho_enabled: true };
      }
      if (String(path).startsWith("/api/munim/site-labor")) {
        return {
          month: "2026-12",
          is_locked: false,
          orders: [{ id: "prj-1", project_code: "PRJ-41", customer_name: "Ambure Ji" }],
          workers_summary: [],
          attendance_rows: [],
          unposted_site_groups: [],
          allocations: [],
        };
      }
      return {};
    });
  });

  it("renders InventoryPortal tabs and opens primary modals", () => {
    render(
      <InventoryPortal
        inventoryData={FIXTURE_INVENTORY_DATA}
        canMunim={true}
        onRefresh={vi.fn()}
        onOpenOrder={vi.fn()}
      />
    );
    expect(screen.getByText("18mm HDHMR Board")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /To Buy & Gate-In/i }));
    expect(screen.getByText("Soft Close Hinges")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Stock Ledger/i }));
    expect(screen.getByText(/18mm HDHMR Board/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Load Stock \/ Gate-In/i }));
    expect(screen.getByText(/Add Another Line/i)).toBeInTheDocument();
  });

  it("renders AttendancePortal tabs and opens cell editor modal", async () => {
    render(<AttendancePortal me={{ display_name: "Kamlesh Bhaiya" }} />);
    await waitFor(() => {
      expect(screen.getByText(/Prakash Ji \(प्रकाश जी\)/)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Grid & Summary/i }));
    await waitFor(() => {
      expect(screen.getByText(/Monthly Hours Summary/i)).toBeInTheDocument();
    });

    const cellButtons = screen.getAllByRole("button", { name: /09:00–18:00/i });
    fireEvent.click(cellButtons[0]);
    expect(screen.getByRole("button", { name: /^Save$/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^Close$/i }));
    fireEvent.click(screen.getByRole("button", { name: /Upload Register/i }));
    expect(screen.getByRole("button", { name: /Scan & Review Diff/i })).toBeInTheDocument();
  });

  it("renders OrderDetailDrawer tabs, accordion, and pipeline toggle", () => {
    const order = {
      id: "prj-1",
      project_code: "PRJ-41",
      customer_name: "Ambure Ji",
      site_area_landmark: "Jaipur",
      pipeline_stage: "execution",
      material_stage: "check_stock",
      payment_stage: "advance_in",
      quoted_total: 2300000,
      paid_cache_inr: 300000,
      items: [
        {
          id: "it-1",
          item_name: "Modular Kitchen",
          stage: "in_shop",
          production_mistri_id: "w-1",
          materials: [
            {
              id: "mat-1",
              item_id: "it-1",
              material_name: "18mm HDHMR",
              category: "ply_wood",
              quantity: 10,
              unit: "sheets",
              status: "needed",
            },
          ],
        },
      ],
      item_materials: [
        {
          id: "mat-1",
          item_id: "it-1",
          material_name: "18mm HDHMR",
          category: "ply_wood",
          quantity: 10,
          unit: "sheets",
          status: "needed",
        },
      ],
      metadata: {},
    };

    render(
      <OrderDetailDrawer
        order={order}
        lookups={{
          pipeline_stages: [{ code: "execution", label: "Execution" }],
          material_stages: [{ code: "check_stock", label: "Check Stock" }],
          item_stages: [{ code: "in_shop", label: "In Shop" }],
          material_categories: [{ code: "ply_wood", label: "Ply / Wood" }],
        }}
        people={FIXTURE_MUNIM_DATA.people}
        inventoryItems={FIXTURE_INVENTORY_DATA.items}
        onClose={vi.fn()}
        onMutated={vi.fn()}
        onOptimisticPatchOrder={vi.fn()}
        onShowUndoToast={vi.fn()}
      />
    );

    expect(screen.getByText("Ambure Ji")).toBeInTheDocument();
    expect(screen.getByText("Modular Kitchen")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /All Materials/i }));
    expect(screen.getByText("18mm HDHMR")).toBeInTheDocument();
  });

  it("renders MunimPortal tabs and directory edit modal", async () => {
    render(<MunimPortal munimData={FIXTURE_MUNIM_DATA} onRefresh={vi.fn()} />);
    expect(screen.getByText("Axis Bank")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Ledger \/ Passbook/i }));
    await waitFor(() => {
      expect(screen.getByPlaceholderText(/Search Party \/ Worker/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /Shared Master Directory/i }));
    fireEvent.click(screen.getByText(/RP Wood/i));
    expect(screen.getByText(/Edit vendor/i)).toBeInTheDocument();
  });

  it("renders AgentCommandBar input pill and Needs Info drawer with goal card", () => {
    render(
      <AgentCommandBar
        domainScope="production"
        viewingProjectId="prj-1"
        paymentAccounts={[]}
        needsInfo={[
          {
            goal_id: "g-1",
            status: "awaiting_confirmation",
            summary_title: "Customer Receipt ₹50,000",
            pending_prompt: "Confirm ₹50,000 from Ambure Ji?",
            collected_slots: { amount_inr: 50000, party_name: "Ambure Ji" },
            missing_slots: [],
            choices: [],
          },
        ]}
        showNeedsInfo={true}
        onCloseNeedsInfo={vi.fn()}
        undoToast={null}
        onDismissUndoToast={vi.fn()}
        onTriggerUndoEvents={vi.fn()}
        onAfterAgentMutation={vi.fn()}
        onViewOrder={vi.fn()}
      />
    );
    expect(screen.getByText(/Needs Info & Clerk Queue \(1\)/i)).toBeInTheDocument();
    expect(screen.getByText("Customer Receipt ₹50,000")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Confirm/i })).toBeInTheDocument();
  });

  it("renders trigger context, duplicate badge, and inline Confirm guard in Needs Info drawer", async () => {
    const onAfterMut = vi.fn();
    mockApiFetch.mockImplementation(async (path) => {
      if (String(path).startsWith("/api/agent/needs-info")) {
        return [
          {
            goal_id: "g-dup",
            owner_name: "Shreyansh",
            source_channel: "telegram",
            created_at: "2026-12-04T06:50:46Z",
            status: "awaiting_confirmation",
            summary_title: "Vista Bill ₹7,316",
            pending_prompt: "Confirm Vista Industries bill?",
            collected_slots: { amount_inr: 7316, party_name: "Vista Industries" },
            missing_slots: [],
            choices: [],
            possible_duplicate: {
              source: "completed_goal",
              source_label: "Approved request",
              match_reason: "Same invoice #5836",
              summary: "Vista Industries · ₹7,316 · Inv #5836",
              matched_date: "2026-12-03",
              matched_by: "Shreyansh",
              matched_by_role: "approved",
              match_count: 1,
              matched_id: "g-old",
            },
          },
          {
            goal_id: "g-clean",
            owner_name: "Ansh",
            source_channel: "web_command_bar",
            created_at: "2026-12-04T07:10:00Z",
            status: "awaiting_confirmation",
            summary_title: "Lalit Advance ₹2,000",
            pending_prompt: "Confirm ₹2,000 to Lalit Ji?",
            collected_slots: { amount_inr: 2000, party_name: "Lalit Ji" },
            missing_slots: [],
            choices: [],
            possible_duplicate: null,
          },
        ];
      }
      return { ok: true, status: "completed", receipt: "Saved" };
    });

    render(
      <AgentCommandBar
        domainScope="munim"
        viewingProjectId={null}
        paymentAccounts={[]}
        needsInfo={[]}
        showNeedsInfo={true}
        onCloseNeedsInfo={vi.fn()}
        onNeedsInfoUpdated={vi.fn()}
        undoToast={null}
        onDismissUndoToast={vi.fn()}
        onTriggerUndoEvents={vi.fn()}
        onAfterAgentMutation={onAfterMut}
        onViewOrder={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText("Possible Duplicate")).toBeInTheDocument();
    });
    expect(screen.getByText(/By Shreyansh .* Telegram/i)).toBeInTheDocument();
    expect(screen.getByText(/By Ansh .* Web/i)).toBeInTheDocument();
    expect(
      screen.getByText(/Matches Approved request .* Vista Industries · ₹7,316 · Inv #5836 · Approved by Shreyansh/i)
    ).toBeInTheDocument();

    const confirmBtns = screen.getAllByRole("button", { name: /^Confirm$/i });
    fireEvent.click(confirmBtns[0]);
    expect(screen.getByText(/Possible duplicate — confirm and post anyway\?/i)).toBeInTheDocument();
    expect(mockApiFetch).not.toHaveBeenCalledWith(
      "/api/agent/goals/g-dup/confirm",
      expect.anything()
    );

    fireEvent.click(screen.getByRole("button", { name: /^Cancel$/i }));
    expect(screen.queryByText(/Possible duplicate — confirm and post anyway\?/i)).not.toBeInTheDocument();

    fireEvent.click(screen.getAllByRole("button", { name: /^Confirm$/i })[0]);
    fireEvent.click(screen.getByRole("button", { name: /Yes, Confirm Anyway/i }));
    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/api/agent/goals/g-dup/confirm",
        expect.objectContaining({ method: "POST" })
      );
    });

    const discardBtns = screen.getAllByRole("button", { name: /^Discard$/i });
    fireEvent.click(discardBtns[0]);
    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/api/agent/goals/g-dup/discard",
        expect.objectContaining({ method: "POST" })
      );
    });

    // Unflagged card confirms in 1 tap without guard
    const remainingConfirmBtns = screen.getAllByRole("button", { name: /^Confirm$/i });
    fireEvent.click(remainingConfirmBtns[1]);
    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/api/agent/goals/g-clean/confirm",
        expect.objectContaining({ method: "POST" })
      );
    });
  });
});
