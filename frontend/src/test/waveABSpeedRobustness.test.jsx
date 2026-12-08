import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import InventoryPortal from "../components/InventoryPortal";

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
  subscribeUnauthorized: () => () => {},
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

const ME_MUNIM = {
  identifier: "shreyansh",
  display_name: "Shreyansh",
  can_login_prod: true,
  can_login_munim: true,
  can_login_attendance: true,
  auth_type: "supabase",
};

const PROD_OVERVIEW = {
  me: {
    person_id: "p-1",
    display_name: "Shreyansh",
    can_login_munim: true,
    auth_type: "supabase",
  },
  people: [],
  orders: [],
  inventory_items: [],
  whos_doing_what: [],
  needs_info: [],
  lookups: {
    pipeline_stages: [],
    material_stages: [],
    item_stages: [],
    material_categories: [],
  },
};

const INV_OVERVIEW = {
  me: { can_login_munim: true },
  kpis: {
    total_stock_value_inr: 1000,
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
      on_hand_qty: 10,
      min_stock_qty: 2,
      avg_unit_cost_inr: 1850,
      stock_value_inr: 18500,
      aliases: [],
      is_active: true,
    },
  ],
  to_buy: [],
  movements: [],
  opening_balance: { movement_count: 0, batch_count: 0, net_opening_value_inr: 0, sku_breakdown: [] },
  categories: [{ code: "ply_wood", label: "Ply / Wood" }],
  active_orders: [{ id: "prj-1", project_code: "PRJ-1", customer_name: "Ambure Ji" }],
  vendors: [],
  payment_accounts: [{ id: "pa-1", code: "cash_galla", display_name: "Cash Galla", is_active: true }],
};

const MUNIM_OVERVIEW = {
  me: { person_id: "p-1", display_name: "Shreyansh", can_login_munim: true },
  payment_accounts: INV_OVERVIEW.payment_accounts,
  project_pnl: [],
  accounts_receivable: { customers: [], total_pending_inr: 0 },
  accounts_payable: { vendors: [], total_pending_inr: 0 },
  customers: [],
  vendors: [],
  people: [],
  needs_info: [],
  zoho_enabled: false,
};

describe("Wave A + B Frontend Lazy Loading & Idempotency", () => {
  beforeEach(() => {
    window.history.replaceState({}, "", "/production");
    mockApiFetch.mockReset();
    fakeSupabase.auth.getSession.mockReset();
  });

  it("lazy-loads ONLY /production on initial load and fetches Inventory/Munim on tab click", async () => {
    fakeSupabase.auth.getSession.mockResolvedValue({
      data: { session: { user: { id: "u-1" } } },
    });
    mockApiFetch.mockImplementation(async (path) => {
      if (path === "/api/me") return ME_MUNIM;
      if (path === "/api/production/overview") return PROD_OVERVIEW;
      if (path === "/api/inventory/overview") return INV_OVERVIEW;
      if (path === "/api/munim/overview") return MUNIM_OVERVIEW;
      return {};
    });

    render(<App />);

    await waitFor(() => {
      expect(screen.getByPlaceholderText(/Search customer, city/i)).toBeInTheDocument();
    });

    expect(mockApiFetch.mock.calls.map((c) => c[0])).toEqual([
      "/api/me",
      "/api/production/overview",
    ]);

    fireEvent.click(screen.getByRole("button", { name: /Inventory/i }));
    await waitFor(() => {
      expect(screen.getByText("18mm HDHMR Board")).toBeInTheDocument();
    });
    expect(mockApiFetch.mock.calls.map((c) => c[0])).toContain("/api/inventory/overview");
    expect(mockApiFetch.mock.calls.map((c) => c[0])).not.toContain("/api/munim/overview");

    fireEvent.click(screen.getByRole("button", { name: /Munim/i }));
    await waitFor(() => {
      expect(mockApiFetch.mock.calls.map((c) => c[0])).toContain("/api/munim/overview");
    });
  });

  it("landing directly on /munim skips /api/production/overview until switching tabs", async () => {
    window.history.replaceState({}, "", "/munim");
    fakeSupabase.auth.getSession.mockResolvedValue({
      data: { session: { user: { id: "u-1" } } },
    });
    mockApiFetch.mockImplementation(async (path) => {
      if (path === "/api/me") return ME_MUNIM;
      if (path === "/api/munim/overview") return MUNIM_OVERVIEW;
      if (path === "/api/production/overview") return PROD_OVERVIEW;
      return {};
    });

    render(<App />);

    await waitFor(() => {
      expect(mockApiFetch.mock.calls.map((c) => c[0])).toEqual([
        "/api/me",
        "/api/munim/overview",
      ]);
    });

    fireEvent.click(screen.getByRole("button", { name: /Production/i }));
    await waitFor(() => {
      expect(mockApiFetch.mock.calls.map((c) => c[0])).toContain("/api/production/overview");
    });
  });

  it("attaches stable idempotency_key on InventoryPortal load and attribute POSTs", async () => {
    mockApiFetch.mockResolvedValue({ ok: true, receipt: "Done" });
    const onRefresh = vi.fn().mockResolvedValue({});

    render(
      <InventoryPortal
        inventoryData={INV_OVERVIEW}
        canMunim={true}
        onRefresh={onRefresh}
        onOpenOrder={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole("button", { name: /Load Stock/i }));
    fireEvent.change(screen.getByPlaceholderText(/e.g. 18mm HDHMR/i), {
      target: { value: "18mm HDHMR Board" },
    });
    const qtyInput = document.querySelector('input[type="number"][placeholder="Qty"]');
    if (qtyInput) fireEvent.change(qtyInput, { target: { value: "2" } });
    const rateInput = document.querySelector('input[type="number"][placeholder="Rate ₹"]');
    if (rateInput) fireEvent.change(rateInput, { target: { value: "1850" } });

    const loadForm = document.querySelector("form");
    fireEvent.submit(loadForm);

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/api/inventory/load",
        expect.objectContaining({ method: "POST" })
      );
    });
    const loadCall = mockApiFetch.mock.calls.find((c) => c[0] === "/api/inventory/load");
    const loadBody = JSON.parse(loadCall[1].body);
    expect(typeof loadBody.idempotency_key).toBe("string");
    expect(loadBody.idempotency_key.length).toBeGreaterThan(8);

    fireEvent.click(screen.getByRole("button", { name: /Attribute to Order/i }));
    const attrForm = document.querySelector("form");
    fireEvent.submit(attrForm);

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/api/inventory/attribute",
        expect.objectContaining({ method: "POST" })
      );
    });
    const attrCall = mockApiFetch.mock.calls.find((c) => c[0] === "/api/inventory/attribute");
    const attrBody = JSON.parse(attrCall[1].body);
    expect(typeof attrBody.idempotency_key).toBe("string");
    expect(attrBody.idempotency_key.length).toBeGreaterThan(8);
  });
});
