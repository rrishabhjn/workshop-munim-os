import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { vi } from "vitest";
import InventoryPortal from "../components/InventoryPortal";
import OrderDetailDrawer from "../components/OrderDetailDrawer";
import OwnerPulseTab from "../components/munim/OwnerPulseTab";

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

describe("Item Pricing, Receivable Fallback, and Order Inventory Totals", () => {
  beforeEach(() => {
    mockApiFetch.mockReset();
    mockApiFetch.mockResolvedValue({ ok: true });
  });

  it("renders item qty x rate, mismatch sync banner, material prices, and bottom inventory total in OrderDetailDrawer", async () => {
    const onMutated = vi.fn().mockResolvedValue(undefined);
    const order = {
      id: "prj-201",
      project_code: "PRJ-201",
      customer_name: "Sharma Ji",
      site_area_landmark: "Jaipur",
      pipeline_stage: "execution",
      material_stage: "check_stock",
      payment_stage: "advance_in",
      quoted_total: 95000,
      paid_cache_inr: 25000,
      items: [
        {
          id: "it-bed",
          item_name: "Master Bed",
          stage: "in_shop",
          quantity: 1,
          unit_price_inr: 60000,
          materials: [
            {
              id: "mat-ply",
              item_id: "it-bed",
              material_name: "18mm HDHMR",
              category: "ply_wood",
              quantity: 6,
              unit: "sheets",
              status: "in_shop",
              price_source: "actual",
              actual_cost_inr: 9300,
              actual_qty: 6,
              effective_unit_rate_inr: 1550,
              movements: [{ id: "mv-1", unit_rate_inr: 1500, is_rate_pending: false }],
            },
          ],
        },
        {
          id: "it-chairs",
          item_name: "Dining Chairs",
          stage: "in_shop",
          quantity: 4,
          unit_price_inr: 10000,
          materials: [],
        },
        {
          id: "it-ward",
          item_name: "Wardrobe",
          stage: "in_shop",
          quantity: 1,
          unit_price_inr: null,
          materials: [],
        },
      ],
      item_materials: [
        {
          id: "mat-ply",
          item_id: "it-bed",
          material_name: "18mm HDHMR",
          category: "ply_wood",
          quantity: 6,
          unit: "sheets",
          status: "in_shop",
          price_source: "actual",
          actual_cost_inr: 9300,
          actual_qty: 6,
          effective_unit_rate_inr: 1550,
          movements: [{ id: "mv-1", unit_rate_inr: 1500, is_rate_pending: false }],
        },
        {
          id: "mat-hinge",
          item_id: "it-bed",
          material_name: "Ebco Hinges",
          category: "hardware",
          quantity: 10,
          unit: "pcs",
          status: "in_shop",
          price_source: "rate_pending",
          has_rate_pending: true,
          movements: [{ id: "mv-rp", is_rate_pending: true }],
        },
        {
          id: "mat-fev",
          item_id: null,
          material_name: "Fevicol SH",
          category: "polish",
          quantity: 2,
          unit: "kg",
          status: "needed",
          price_source: "estimate",
          estimated_unit_rate_inr: 200,
          estimated_cost_inr: 400,
          movements: [],
        },
      ],
      inventory_summary: {
        actual_total_inr: 10500,
        rate_pending_count: 1,
        estimated_total_inr: 400,
        estimated_lines_count: 1,
        unlinked_movements: [
          {
            id: "mv-orphan",
            material_label: "Extra Screws Box",
            qty_abs: 1,
            unit: "box",
            unit_rate_inr: 1200,
            total_inr: 1200,
            is_rate_pending: false,
            created_at: "2026-12-01T10:00:00Z",
          },
        ],
      },
      metadata: {},
    };

    render(
      <OrderDetailDrawer
        order={order}
        lookups={{
          pipeline_stages: [{ code: "execution", label: "Execution" }],
          material_stages: [{ code: "check_stock", label: "Check Stock" }],
          item_stages: [{ code: "in_shop", label: "In Shop" }],
          material_categories: [
            { code: "ply_wood", label: "Ply / Wood" },
            { code: "hardware", label: "Hardware" },
            { code: "polish", label: "Polish / Adhesive" },
          ],
        }}
        people={[]}
        inventoryItems={[]}
        onClose={vi.fn()}
        onMutated={onMutated}
        onOptimisticPatchOrder={vi.fn()}
        onShowUndoToast={vi.fn()}
      />
    );

    // Items total = 60,000 + 40,000 = ₹1,00,000 vs quoted ₹95,000
    expect(screen.getByText(/Furniture Items Total \(2\/3 priced\)/i)).toBeInTheDocument();
    expect(screen.getByText("×4")).toBeInTheDocument();
    expect(screen.getByText("Unpriced")).toBeInTheDocument();

    const syncBtn = screen.getByRole("button", { name: /Sync Deal Value to ₹1,00,000/i });
    fireEvent.click(syncBtn);
    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/api/production/orders/prj-201",
        expect.objectContaining({
          method: "PATCH",
          body: JSON.stringify({ quoted_total: 100000 }),
        })
      );
    });

    // Switch to All Materials tab to verify line prices, unlinked movements & bottom sum
    fireEvent.click(screen.getByRole("button", { name: /All Materials/i }));
    expect(screen.getByText("₹9,300")).toBeInTheDocument();
    expect(screen.getByText("Rate Pending")).toBeInTheDocument();
    expect(screen.getByText("~₹400 est.")).toBeInTheDocument();
    expect(screen.getByText("Extra Screws Box")).toBeInTheDocument();
    expect(screen.getByText("Total Inventory Assigned (Actual)")).toBeInTheDocument();
    expect(screen.getByText("₹10,500")).toBeInTheDocument();
    expect(screen.getByText("1 Rate Pending")).toBeInTheDocument();
  });

  it("renders InventoryPortal By Order tab with item prices, Enter Rate modal, and bottom sum", () => {
    const inventoryData = {
      me: { can_login_munim: true },
      kpis: {
        total_stock_value_inr: 15000,
        sku_count: 1,
        low_stock_count: 0,
        rate_pending_count: 1,
      },
      items: [],
      to_buy: [],
      movements: [],
      order_inventory: [
        {
          project_id: "prj-201",
          project_code: "PRJ-201",
          customer_name: "Sharma Ji",
          status: "active",
          site_area_landmark: "Jaipur",
          actual_total_inr: 6000,
          rate_pending_count: 1,
          estimated_total_inr: 400,
          estimated_lines_count: 1,
          movement_count: 2,
          materials: [
            {
              id: "mat-ply",
              material_name: "18mm HDHMR",
              category: "ply_wood",
              category_label: "Ply / Wood",
              item_name: "Master Bed",
              status: "in_shop",
              quantity: 4,
              actual_qty: 4,
              unit: "sheets",
              effective_unit_rate_inr: 1500,
              actual_cost_inr: 6000,
              movements: [{ id: "mv-1", is_rate_pending: false }],
            },
            {
              id: "mat-hinge",
              material_name: "Ebco Hinges",
              category: "hardware",
              category_label: "Hardware",
              item_name: "Master Bed",
              status: "in_shop",
              quantity: 10,
              actual_qty: 10,
              unit: "pcs",
              has_rate_pending: true,
              movements: [
                {
                  id: "mv-rp",
                  material_label: "Ebco Hinges",
                  qty_delta: 10,
                  unit: "pcs",
                  is_rate_pending: true,
                },
              ],
            },
          ],
          unlinked_movements: [],
        },
      ],
      active_orders: [],
      vendors: [],
      payment_accounts: [{ id: "acc-axis", display_name: "Axis Bank" }],
    };

    render(
      <InventoryPortal
        inventoryData={inventoryData}
        canMunim={true}
        onRefresh={vi.fn()}
        onOpenOrder={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole("button", { name: /By Order/i }));
    expect(screen.getByText("Total Inventory Assigned (Actual)")).toBeInTheDocument();
    expect(screen.getAllByText("₹6,000").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText(/₹1,500/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^Enter Rate$/i }));
    expect(screen.getByText(/Enter Rate \(Sync to Zoho\)/i)).toBeInTheDocument();
  });

  it("renders OwnerPulseTab with From Items fallback receivable in inline Accounts Receivable panel", () => {
    render(
      <OwnerPulseTab
        cashGalla={[]}
        floats={[]}
        banks={[]}
        pnlRows={[
          {
            project_id: "prj-201",
            project_code: "PRJ-201",
            customer_name: "Sharma Ji",
            pipeline_stage: "execution",
            quoted_total: 0,
            items_total_inr: 70000,
            effective_order_total: 70000,
            order_total_source: "items_sum",
            priced_items_count: 2,
            total_items_count: 3,
            is_items_pricing_partial: true,
            total_revenue: 20000,
            total_cost: 5000,
            balance_pending: 50000,
            net_profit: 15000,
          },
        ]}
        openLedgerForAccount={vi.fn()}
      />
    );

    const arPanel = screen.getByRole("region", {
      name: /Accounts Receivable List/i,
    });
    expect(within(arPanel).getByText("Items 2/3")).toBeInTheDocument();
    expect(within(arPanel).getByText(/From Items: ₹70,000/i)).toBeInTheDocument();
    expect(within(arPanel).getByText("₹50,000")).toBeInTheDocument();
  });
});
