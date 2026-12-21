import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import MunimLedgerTab from "../components/munim/MunimLedgerTab";
import SitePnlTab from "../components/munim/SitePnlTab";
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

const FIXTURE_PNL = {
  summary: {
    total_deal_value_inr: 1000000,
    total_site_costs_inr: 34000,
    total_collected_inr: 400000,
    unassigned_total_inr: 27500,
    unallocated_overhead_fy_inr: 30000,
    fy_start: "2026-04-01",
  },
  sites: [
    {
      project_id: "prj-sharma",
      project_code: "PRJ-104",
      customer_name: "Vikas Sharma",
      site_area_landmark: "Jaipur",
      status: "active",
      pipeline_stage: "execution",
      effective_order_total: 1000000,
      collected_inr: 400000,
      balance_pending_inr: 600000,
      materials_inr: 18000,
      labor_inr: 6000,
      subcontractor_inr: 10000,
      transport_inr: 0,
      site_other_inr: 0,
      total_cost_inr: 34000,
      deal_margin_inr: 966000,
      deal_margin_pct: 96.6,
      cash_position_inr: 366000,
      itemized: {
        materials: [{ id: "m1", date: "2026-11-10", label: "18mm HDHMR Ply", detail: "10 sheets", amount_inr: 18000 }],
        labor: [{ id: "l1", date: "2026-11-15", label: "Lalit Ji", detail: "4d", amount_inr: 6000 }],
        contractors: [{ id: "c1", date: "2026-11-20", label: "Ramesh Painter", detail: "Polish", amount_inr: 10000 }],
        transport_and_other: [],
      },
    },
  ],
  orders: [
    { id: "prj-sharma", project_code: "PRJ-104", customer_name: "Vikas Sharma", status: "active", pipeline_stage: "execution" },
    { id: "prj-mehta", project_code: "PRJ-108", customer_name: "Anil Mehta", status: "completed", pipeline_stage: "completed" },
  ],
};

const FIXTURE_ASSIGN = {
  fy_start: "2026-04-01",
  date_from: "2026-04-01",
  date_to: "2026-12-21",
  unassigned_total_inr: 27500,
  unallocated_overhead_fy_inr: 30000,
  running_vendors: [
    {
      vendor_key: "vid:v-ramesh",
      vendor_id: "v-ramesh",
      vendor_name: "Ramesh Painter",
      default_bucket: "subcontractor",
      source_account_name: "Subcontractor",
      paid_fy_inr: 25000,
      assigned_inr: 0,
      unallocated_inr: 25000,
      payout_count: 2,
      payouts: [
        { id: "e1", date: "2026-11-01", account_name: "Axis Bank", amount_inr: 10000, description: "Adv" },
        { id: "e2", date: "2026-11-12", account_name: "Axis Bank", amount_inr: 15000, description: "Running" },
      ],
      recent_site_assignments: [],
    },
  ],
  other_unassigned: [
    {
      id: "e3",
      entry_type: "expense",
      date: "2026-11-20",
      party_name: "Tempo Bhada",
      account_name: "Cash Galla",
      source_account_name: "Transportation Expense",
      default_bucket: "transport",
      amount_inr: 2500,
      remaining_inr: 2500,
    },
  ],
  recent_assignments: [
    {
      batch_id: "b-1",
      allocation_kind: "pool_reclass",
      allocation_date: "2026-12-01",
      party_name: "Ramesh Painter",
      zoho_sync_status: "synced",
      can_void: true,
      total_inr: 5000,
      lines: [{ id: "a1", project_code: "PRJ-104", customer_name: "Vikas Sharma", amount_inr: 5000 }],
    },
  ],
  orders: FIXTURE_PNL.orders,
};

describe("Site P&L & Expense Attribution UI", () => {
  beforeEach(() => {
    mockApiFetch.mockReset();
  });

  it("renders 2-pill SitePnlTab, expands site card, opens Assign modal & submits split", async () => {
    mockApiFetch.mockImplementation((url) => {
      if (String(url).startsWith("/api/munim/site-pnl?")) return Promise.resolve(FIXTURE_PNL);
      if (String(url).startsWith("/api/munim/site-expenses/assign-queue")) return Promise.resolve(FIXTURE_ASSIGN);
      if (String(url) === "/api/munim/site-expenses/allocate") return Promise.resolve({ ok: true, receipt: "Assigned ₹25,000" });
      if (String(url) === "/api/munim/site-expenses/dismiss-overhead") return Promise.resolve({ ok: true });
      if (String(url).includes("/void")) return Promise.resolve({ ok: true, receipt: "Voided" });
      return Promise.resolve({});
    });

    render(<SitePnlTab onMutated={vi.fn()} />);

    expect(await screen.findByText(/Vikas Sharma/i)).toBeInTheDocument();
    expect(screen.getByText(/Shop Overheads \(FY\)/i)).toBeInTheDocument();

    // Expand site card for cash position + itemized lines
    fireEvent.click(screen.getByRole("button", { name: /PRJ-104/i }));
    expect(screen.getByText(/Cash position:/i)).toBeInTheDocument();
    expect(screen.getByText(/18mm HDHMR Ply/i)).toBeInTheDocument();

    // Switch to Assign Expenses pill
    fireEvent.click(screen.getByRole("button", { name: /Assign Expenses/i }));
    expect(await screen.findByText(/Ramesh Painter/i)).toBeInTheDocument();
    expect(screen.getByText(/Tempo Bhada/i)).toBeInTheDocument();

    // Expand vendor payout dates
    fireEvent.click(screen.getByRole("button", { name: /Ramesh Painter/i }));
    expect(screen.getByText(/FY Payouts/i)).toBeInTheDocument();

    // Open Assign to Site modal & test Split Equally
    const assignBtns = screen.getAllByRole("button", { name: /Assign to Site/i });
    fireEvent.click(assignBtns[0]);
    expect(await screen.findByRole("dialog", { name: /Assign Ramesh Painter/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Add Site/i }));
    fireEvent.click(screen.getByRole("button", { name: /Split Equally/i }));

    fireEvent.change(screen.getByLabelText("Customer site 1"), { target: { value: "prj-sharma" } });
    fireEvent.change(screen.getByLabelText("Customer site 2"), { target: { value: "prj-mehta" } });
    fireEvent.click(screen.getByRole("button", { name: /Save & Post/i }));

    await waitFor(() =>
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/api/munim/site-expenses/allocate",
        expect.objectContaining({ method: "POST" })
      )
    );

    // Dismiss Tempo as overhead
    fireEvent.click(screen.getByRole("button", { name: /^Overhead$/i }));
    await waitFor(() =>
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/api/munim/site-expenses/dismiss-overhead",
        expect.objectContaining({ method: "POST" })
      )
    );

    // Expand collapsed Recent Assignments & verify 2-tap Void
    fireEvent.click(screen.getByRole("button", { name: /Recent Assignments \(1\)/i }));
    fireEvent.click(screen.getByRole("button", { name: /^Void$/i }));
    fireEvent.click(screen.getByRole("button", { name: /Confirm Void/i }));
    await waitFor(() =>
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/api/munim/site-expenses/b-1/void",
        expect.objectContaining({ method: "POST" })
      )
    );
  }, 15000);

  it("renders site badge and Assign button on MunimLedgerTab rows", () => {
    const onAssign = vi.fn();
    render(
      <MunimLedgerTab
        ledgerSearch=""
        setLedgerSearch={vi.fn()}
        onSubmitSearch={vi.fn()}
        onClearSearch={vi.fn()}
        ledgerAccount=""
        onSelectAccount={vi.fn()}
        accounts={[]}
        ledgerLoading={false}
        onRefresh={vi.fn()}
        ledgerType=""
        onSelectType={vi.fn()}
        onSelectPreset={vi.fn()}
        onChangeDate={vi.fn()}
        ledgerRows={[
          {
            id: "e1",
            date: "2026-11-12",
            entry_type: "expense",
            direction: "out",
            amount_inr: 15000,
            category_or_offset: "Subcontractor",
            party_name: "Ramesh Painter",
            description: "Running payout",
            site_badge: {
              status: "pool",
              label: "Running Pool",
              can_assign: true,
              mode: "vendor_pool",
            },
          },
        ]}
        ledgerError=""
        onAssignExpense={onAssign}
      />
    );
    expect(screen.getByText("Running Pool")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Assign$/i }));
    expect(onAssign).toHaveBeenCalledTimes(1);
  });

  it("hides P&L tab in OrderDetailDrawer when canMunim=false and loads OrderPnlTab when canMunim=true", async () => {
    mockApiFetch.mockResolvedValue(FIXTURE_PNL.sites[0]);
    const order = {
      id: "prj-sharma",
      project_code: "PRJ-104",
      customer_name: "Vikas Sharma",
      pipeline_stage: "execution",
      material_stage: "all_in_shop",
      payment_stage: "advance_in",
      quoted_total: 1000000,
      paid_cache_inr: 400000,
      items: [],
      item_materials: [],
    };
    const { rerender } = render(
      <OrderDetailDrawer
        order={order}
        lookups={{ pipeline_stages: [], material_stages: [], item_stages: [] }}
        people={[]}
        canMunim={false}
        onClose={vi.fn()}
        onMutated={vi.fn()}
        onShowUndoToast={vi.fn()}
      />
    );
    expect(screen.queryByRole("button", { name: /^P&L$/i })).not.toBeInTheDocument();

    rerender(
      <OrderDetailDrawer
        order={order}
        lookups={{ pipeline_stages: [], material_stages: [], item_stages: [] }}
        people={[]}
        canMunim={true}
        onClose={vi.fn()}
        onMutated={vi.fn()}
        onShowUndoToast={vi.fn()}
      />
    );
    fireEvent.click(screen.getByRole("button", { name: /^P&L$/i }));
    expect(await screen.findByText(/18mm HDHMR Ply/i)).toBeInTheDocument();
    expect(mockApiFetch).toHaveBeenCalledWith("/api/munim/site-pnl/orders/prj-sharma");
  });

  it("hides settled vendors, supports 1-tap Inventory toggle and Excluded suppliers Include", async () => {
    const assignFixture = {
      ...FIXTURE_ASSIGN,
      running_vendors: [
        {
          ...FIXTURE_ASSIGN.running_vendors[0],
          vendor_key: "vid:v-singh",
          vendor_id: "v-singh",
          vendor_name: "Singh Plywood",
          vendor_kind: "supplier",
          default_bucket: "materials",
          paid_fy_inr: 200000,
          assigned_inr: 0,
          unallocated_inr: 200000,
        },
        {
          vendor_key: "vid:v-done",
          vendor_id: "v-done",
          vendor_name: "Vinod Mistri",
          vendor_kind: "supplier",
          default_bucket: "subcontractor",
          paid_fy_inr: 3670,
          assigned_inr: 3670,
          unallocated_inr: 0,
          payout_count: 1,
          payouts: [],
          recent_site_assignments: [],
        },
      ],
      excluded_inventory_vendors: [
        {
          vendor_id: "v-amba",
          vendor_name: "Amba Laminate Pvt Ltd",
          doc_count: 1,
          total_fy_inr: 49033,
        },
      ],
      other_unassigned: [],
    };
    mockApiFetch.mockImplementation((url) => {
      if (String(url).startsWith("/api/munim/site-pnl?")) return Promise.resolve(FIXTURE_PNL);
      if (String(url).startsWith("/api/munim/site-expenses/assign-queue")) return Promise.resolve(assignFixture);
      if (String(url).startsWith("/api/munim/vendors/")) return Promise.resolve({ ok: true });
      return Promise.resolve({});
    });

    render(<SitePnlTab onMutated={vi.fn()} />);
    await screen.findByText(/Vikas Sharma/i);
    fireEvent.click(screen.getByRole("button", { name: /Assign Expenses/i }));

    // Settled vendor hidden by default
    expect(await screen.findByText(/Singh Plywood/i)).toBeInTheDocument();
    expect(screen.queryByText(/Vinod Mistri/i)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Show settled \(1\)/i }));
    expect(screen.getByText(/Vinod Mistri/i)).toBeInTheDocument();

    // 1-tap Inventory button on open non-contractor row
    fireEvent.click(screen.getByRole("button", { name: /📦 Inventory/i }));
    await waitFor(() =>
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/api/munim/vendors/v-singh",
        expect.objectContaining({
          method: "PATCH",
          body: JSON.stringify({ tracks_inventory: true }),
        })
      )
    );

    // Excluded inventory suppliers toggle & Include button
    fireEvent.click(
      screen.getByRole("button", { name: /Excluded inventory suppliers \(1\)/i })
    );
    expect(screen.getByText(/Amba Laminate Pvt Ltd/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Include$/i }));
    await waitFor(() =>
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/api/munim/vendors/v-amba",
        expect.objectContaining({
          method: "PATCH",
          body: JSON.stringify({ tracks_inventory: false }),
        })
      )
    );
  }, 15000);
});
