import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { vi } from "vitest";
import AllOrdersBoard from "../components/AllOrdersBoard";

const mockApiFetch = vi.fn();
const fakeSupabase = {
  auth: {
    getSession: vi.fn(),
    onAuthStateChange: vi.fn(() => ({
      data: { subscription: { unsubscribe: vi.fn() } },
    })),
    signInWithOAuth: vi.fn(),
    signOut: vi.fn(),
  },
};

vi.mock("../lib/api", () => ({
  apiFetch: (...args) => mockApiFetch(...args),
  getSupabaseClient: () => fakeSupabase,
  initSupabaseClient: () => Promise.resolve(fakeSupabase),
  getTelegramInitData: () => "",
  subscribePendingRequests: () => () => {},
  parseErrorMessage: (err, fallback = "Something went wrong.") =>
    err?.message || fallback,
}));

vi.mock("../lib/toast", () => ({
  subscribeToasts: (fn) => {
    fn([]);
    return () => {};
  },
  toast: {
    success: vi.fn(),
    error: vi.fn(),
    info: vi.fn(),
    dismiss: vi.fn(),
  },
}));

import App from "../App";

const LOOKUPS = {
  pipeline_stages: [
    { code: "lead", label: "Lead" },
    { code: "design", label: "Design" },
    { code: "estimating", label: "Estimating" },
    { code: "quoted_awaiting_advance", label: "Quoted to Customer / Awaiting Advance" },
    { code: "site_sizing_boq", label: "Site Sizing / BOQ" },
    { code: "execution", label: "Execution" },
    { code: "completed", label: "Completed" },
    { code: "on_hold", label: "On Hold" },
    { code: "lost", label: "Lost / Dropped" },
  ],
  material_stages: [
    { code: "not_started", label: "Not Started" },
    { code: "check_stock", label: "Check Stock" },
    { code: "ordered_pending", label: "Ordered (Pending)" },
    { code: "all_in_shop", label: "All In Shop" },
  ],
  item_stages: [
    { code: "in_shop", label: "In Shop" },
    { code: "packed_ready", label: "Packed / Ready" },
    { code: "at_site", label: "At Site" },
    { code: "qc_done", label: "QC Done" },
  ],
};

const PEOPLE = [
  { id: "m-ramesh", full_name: "Ramesh Mistri", person_type: "contractor_mistri" },
  { id: "m-suresh", full_name: "Suresh Mistri", person_type: "salaried_karigar" },
  { id: "op-ansh", full_name: "Ansh", person_type: "operator" },
];

function makeSampleOrders() {
  return [
    {
      id: "ord-lead",
      project_code: "PRJ-101",
      customer_name: "Zoya Khan",
      site_area_landmark: "Ajmer",
      rough_scope: "TV Unit & Console",
      status: "active",
      pipeline_stage: "lead",
      material_stage: "not_started",
      payment_stage: "advance_pending",
      quoted_total: 80000,
      paid_cache_inr: 0,
      promised_delivery_date: "2026-12-28",
      pipeline_stage_at: "2026-11-20T00:00:00Z",
      updated_at: "2026-12-05T12:00:00Z",
      items: [],
      item_materials: [],
    },
    {
      id: "ord-sizing",
      project_code: "PRJ-102",
      customer_name: "Bansal House",
      site_area_landmark: "Beawar",
      rough_scope: "Master Wardrobe",
      status: "active",
      pipeline_stage: "site_sizing_boq",
      material_stage: "check_stock",
      payment_stage: "advance_in",
      sizing_mistri_id: "m-suresh",
      boq_scope_changed: true,
      quoted_total: 200000,
      paid_cache_inr: 50000,
      promised_delivery_date: "2026-12-25",
      pipeline_stage_at: "2026-11-25T00:00:00Z",
      updated_at: "2026-12-01T10:00:00Z",
      items: [],
      item_materials: [
        { id: "mat-1", material_name: "18mm HDHMR", status: "needed", quantity: 8, unit: "sheets" },
      ],
    },
    {
      id: "ord-workshop",
      project_code: "PRJ-103",
      customer_name: "Mehta Residence",
      site_area_landmark: "Jaipur",
      rough_scope: "Modular Kitchen",
      status: "active",
      pipeline_stage: "execution",
      material_stage: "ordered_pending",
      payment_stage: "advance_in",
      quoted_total: 350000,
      paid_cache_inr: 150000,
      promised_delivery_date: "2026-12-22",
      pipeline_stage_at: "2026-11-18T00:00:00Z",
      updated_at: "2026-12-04T09:00:00Z",
      items: [
        {
          id: "it-kitchen",
          item_name: "Modular Kitchen",
          quantity: 1,
          stage: "in_shop",
          production_mistri_id: "m-ramesh",
          materials: [
            { id: "mat-2", material_name: "Acrylic Laminate", status: "ordered", quantity: 6, unit: "sheets" },
          ],
        },
      ],
      item_materials: [
        { id: "mat-2", item_id: "it-kitchen", material_name: "Acrylic Laminate", status: "ordered", quantity: 6, unit: "sheets" },
      ],
    },
    {
      id: "ord-dispatch",
      project_code: "PRJ-104",
      customer_name: "Agarwal Villa",
      site_area_landmark: "Kishangarh",
      rough_scope: "2 Beds + Side Tables",
      status: "active",
      pipeline_stage: "execution",
      material_stage: "all_in_shop",
      payment_stage: "partial_paid",
      quoted_total: 150000,
      paid_cache_inr: 100000,
      promised_delivery_date: "2026-12-19",
      pipeline_stage_at: "2026-11-15T00:00:00Z",
      updated_at: "2026-12-05T08:00:00Z",
      items: [
        {
          id: "it-bed",
          item_name: "King Bed",
          quantity: 2,
          stage: "packed_ready",
          production_mistri_id: "m-ramesh",
          materials: [
            { id: "mat-3", material_name: "Teak Veneer", status: "in_shop", quantity: 4, unit: "sheets" },
          ],
        },
        {
          id: "it-side",
          item_name: "Side Tables",
          quantity: 2,
          stage: "qc_done",
          production_mistri_id: "m-suresh",
          assembly_mistri_id: "m-suresh",
          materials: [],
        },
      ],
      item_materials: [
        { id: "mat-3", item_id: "it-bed", material_name: "Teak Veneer", status: "in_shop", quantity: 4, unit: "sheets" },
      ],
    },
  ];
}

describe("Upgraded All Orders Landing Page", () => {
  beforeEach(() => {
    window.localStorage.clear();
    mockApiFetch.mockReset();
    fakeSupabase.auth.getSession.mockReset();
  });

  it("lands directly on AllOrdersBoard in Production without Who's Doing What tab", async () => {
    fakeSupabase.auth.getSession.mockResolvedValue({
      data: { session: { user: { id: "u-1" } } },
    });
    mockApiFetch.mockImplementation(async (path) => {
      if (path === "/api/me") {
        return {
          identifier: "shreyansh",
          display_name: "Shreyansh",
          can_login_prod: true,
          can_login_munim: true,
          can_login_attendance: true,
          auth_type: "supabase",
        };
      }
      if (path === "/api/production/overview") {
        return {
          me: {
            person_id: "op-1",
            display_name: "Shreyansh",
            can_login_munim: true,
            auth_type: "supabase",
          },
          people: PEOPLE,
          orders: makeSampleOrders(),
          whos_doing_what: [],
          needs_info: [],
          lookups: LOOKUPS,
        };
      }
      return {};
    });

    render(<App />);

    await waitFor(() => {
      expect(screen.getByPlaceholderText(/Search customer, city/i)).toBeInTheDocument();
    });

    expect(screen.queryByText(/Who's Doing What/i)).not.toBeInTheDocument();
    expect(screen.getByText("Dispatch & Site")).toBeInTheDocument();
    expect(screen.getByText("In Workshop")).toBeInTheDocument();
    expect(screen.getByText("Pre-Production")).toBeInTheDocument();
  });

  it("groups closest-to-delivery first, prioritizes Site Sizing in Pre-Prod, and hides due dates/aging timers", () => {
    const { container } = render(
      <AllOrdersBoard
        lookups={LOOKUPS}
        people={PEOPLE}
        orders={makeSampleOrders()}
        selectedOrderId={null}
        onSelectOrder={vi.fn()}
        onMutated={vi.fn()}
      />
    );

    const text = container.textContent || "";
    const posDispatch = text.indexOf("Agarwal Villa");
    const posWorkshop = text.indexOf("Mehta Residence");
    const posSizing = text.indexOf("Bansal House");
    const posLead = text.indexOf("Zoya Khan");

    expect(posDispatch).toBeGreaterThan(-1);
    expect(posWorkshop).toBeGreaterThan(posDispatch);
    expect(posSizing).toBeGreaterThan(posWorkshop);
    expect(posLead).toBeGreaterThan(posSizing);

    // Explicitly verify due dates and stage-aging timers are absent
    expect(screen.queryByText(/Due\s+\d/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/\bToday\b/i)).not.toBeInTheDocument();
    expect(screen.getByText(/Scope Changed/i)).toBeInTheDocument();
    expect(screen.getByText(/Pre-Dispatch Gate/i)).toBeInTheDocument();
  });

  it("renders KPI strip totals and filters on KPI click", () => {
    render(
      <AllOrdersBoard
        lookups={LOOKUPS}
        people={PEOPLE}
        orders={makeSampleOrders()}
        selectedOrderId={null}
        onSelectOrder={vi.fn()}
        onMutated={vi.fn()}
      />
    );

    const kpiActive = screen.getByTestId("kpi-active_all");
    expect(within(kpiActive).getByText("4")).toBeInTheDocument();

    const kpiPending = screen.getByTestId("kpi-payment_pending");
    // 80k + 150k + 200k + 50k = ₹4,80,000
    expect(within(kpiPending).getByText("₹4,80,000")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("kpi-packed_gate"));
    expect(screen.getByText("Agarwal Villa")).toBeInTheDocument();
    expect(screen.queryByText("Mehta Residence")).not.toBeInTheDocument();

    // Clicking again resets to All Active
    fireEvent.click(screen.getByTestId("kpi-packed_gate"));
    expect(screen.getByText("Mehta Residence")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("kpi-needs_material"));
    expect(screen.getByText("Bansal House")).toBeInTheDocument();
    expect(screen.queryByText("Agarwal Villa")).not.toBeInTheDocument();
  });

  it("filters by Mistri dropdown and reorders via Sort selector", () => {
    const { container } = render(
      <AllOrdersBoard
        lookups={LOOKUPS}
        people={PEOPLE}
        orders={makeSampleOrders()}
        selectedOrderId={null}
        onSelectOrder={vi.fn()}
        onMutated={vi.fn()}
      />
    );

    const mistriSelect = screen.getByLabelText(/Filter by Mistri/i);
    fireEvent.change(mistriSelect, { target: { value: "m-ramesh" } });
    expect(screen.getByText("Agarwal Villa")).toBeInTheDocument();
    expect(screen.getByText("Mehta Residence")).toBeInTheDocument();
    expect(screen.queryByText("Bansal House")).not.toBeInTheDocument();
    expect(screen.queryByText("Zoya Khan")).not.toBeInTheDocument();

    fireEvent.change(mistriSelect, { target: { value: "unassigned" } });
    expect(screen.getByText("Zoya Khan")).toBeInTheDocument();
    expect(screen.queryByText("Agarwal Villa")).not.toBeInTheDocument();

    fireEvent.change(mistriSelect, { target: { value: "all" } });
    const sortSelect = screen.getByLabelText(/Sort orders/i);
    fireEvent.change(sortSelect, { target: { value: "name_asc" } });
    const text = container.textContent || "";
    expect(text.indexOf("Bansal House")).toBeLessThan(text.indexOf("Zoya Khan"));
  });

  it("expands read-only inline item peek without opening drawer, and opens drawer on row click", () => {
    const onSelectOrder = vi.fn();
    render(
      <AllOrdersBoard
        lookups={LOOKUPS}
        people={PEOPLE}
        orders={makeSampleOrders()}
        selectedOrderId={null}
        onSelectOrder={onSelectOrder}
        onMutated={vi.fn()}
      />
    );

    const peekBtn = screen.getByRole("button", {
      name: /Peek items for Agarwal Villa/i,
    });
    fireEvent.click(peekBtn);

    expect(onSelectOrder).not.toHaveBeenCalled();
    expect(screen.getByText("King Bed")).toBeInTheDocument();
    expect(screen.getByText("Side Tables")).toBeInTheDocument();
    expect(screen.getAllByText("×2")).toHaveLength(2);

    fireEvent.click(screen.getByText("Mehta Residence"));
    expect(onSelectOrder).toHaveBeenCalledWith("ord-workshop");
  });

  it("switches cleanly between List, Cards, and Board views and persists choice", () => {
    const { unmount } = render(
      <AllOrdersBoard
        lookups={LOOKUPS}
        people={PEOPLE}
        orders={makeSampleOrders()}
        selectedOrderId={null}
        onSelectOrder={vi.fn()}
        onMutated={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole("button", { name: /^Board$/i }));
    expect(window.localStorage.getItem("tfc_orders_view_mode")).toBe("board");
    expect(screen.getByText("Dispatch & Site")).toBeInTheDocument();
    expect(screen.getByText("In Workshop")).toBeInTheDocument();
    expect(screen.getByText("Pre-Production")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^Cards$/i }));
    expect(window.localStorage.getItem("tfc_orders_view_mode")).toBe("cards");
    expect(screen.getByText("Agarwal Villa")).toBeInTheDocument();

    unmount();

    render(
      <AllOrdersBoard
        lookups={LOOKUPS}
        people={PEOPLE}
        orders={makeSampleOrders()}
        selectedOrderId={null}
        onSelectOrder={vi.fn()}
        onMutated={vi.fn()}
      />
    );
    expect(
      screen.getByRole("button", { name: /^Cards$/i })
    ).toHaveAttribute("aria-pressed", "true");
  });
});
