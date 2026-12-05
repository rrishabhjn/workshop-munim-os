import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import AllOrdersBoard from "../components/AllOrdersBoard";
import MunimPortal from "../components/MunimPortal";
import MunimLedgerTab from "../components/munim/MunimLedgerTab";
import { getLedgerDatePresets } from "../components/munim/ledgerDatePresets";
import { matchesSearchQuery } from "../lib/search";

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

const MUNIM_FIXTURE = {
  payment_accounts: [
    {
      id: "acc-rgb",
      code: "rgb",
      display_name: "RGB",
      account_kind: "bank",
      cached_balance_inr: 42469.68,
    },
    {
      id: "acc-galla",
      code: "cash_galla",
      display_name: "Cash Galla",
      account_kind: "cash_galla",
      cached_balance_inr: 130000,
    },
  ],
  project_pnl: [],
  customers: [],
  vendors: [],
  people: [],
};

describe("Unified Search, Date Presets & Ledger Regression Tests", () => {
  beforeEach(() => {
    mockApiFetch.mockReset();
  });

  it("matchesSearchQuery supports multi-word AND, Indian numbers, honorifics, and Hindi", () => {
    expect(
      matchesSearchQuery("jeetu salary ₹2,000", [
        "Jeetu",
        "Salaries and Employee Wages",
        2000,
      ])
    ).toBe(true);
    expect(matchesSearchQuery("jeetu 5000", ["Jeetu", 2000])).toBe(false);
    expect(matchesSearchQuery("Lalit Ji", ["Lalit"])).toBe(true);
    expect(matchesSearchQuery("ललित", ["Lalit Ji", "ललित जी"])).toBe(true);
  });

  it("getLedgerDatePresets shows Current FY in Dec 2026 and exposes Last FY from Apr 2027", () => {
    const dec2026 = getLedgerDatePresets(new Date("2026-12-05T10:00:00Z"));
    expect(dec2026.map((p) => p.id)).toEqual([
      "this_month",
      "last_30d",
      "current_fy",
      "all",
      "custom",
    ]);
    expect(dec2026.find((p) => p.id === "current_fy")).toMatchObject({
      label: "FY 26–27",
      dateFrom: "2026-04-01",
      dateTo: "2027-03-31",
    });

    const apr2027 = getLedgerDatePresets(new Date("2027-04-01T10:00:00Z"));
    expect(apr2027.map((p) => p.id)).toEqual([
      "this_month",
      "last_30d",
      "current_fy",
      "last_fy",
      "all",
      "custom",
    ]);
    expect(apr2027.find((p) => p.id === "last_fy")).toMatchObject({
      label: "FY 26–27",
      dateFrom: "2026-04-01",
      dateTo: "2027-03-31",
    });
  });

  it("unmounts all duplicate-ID opening balance cards when filtering Ledger to jiten", async () => {
    const initialRows = [
      {
        id: "ze-other",
        date: "2026-12-05",
        entry_type: "expense",
        direction: "out",
        amount_inr: 497,
        account_name: "Cash Galla",
        category_or_offset: "Tea",
        party_name: "Tea Stall",
        description: "Tea",
        reference_number: "MUNIM-1",
      },
      {
        id: "ze-jeetu",
        date: "2026-12-04",
        entry_type: "expense",
        direction: "out",
        amount_inr: 2000,
        account_name: "RGB",
        category_or_offset: "Salaries and Employee Wages",
        party_name: "Jeetu",
        description: "Salary",
        reference_number: "MUNIM-2",
      },
      {
        id: "3564379000000185001",
        date: "2026-11-23",
        entry_type: "customer_receipt",
        direction: "opening",
        amount_inr: 42469.68,
        account_name: "RGB",
        category_or_offset: "Opening Balance",
        party_name: "",
        description: "",
        reference_number: "",
      },
      {
        id: "3564379000000185001",
        date: "2026-11-23",
        entry_type: "customer_receipt",
        direction: "opening",
        amount_inr: 130000,
        account_name: "Cash Galla",
        category_or_offset: "Opening Balance",
        party_name: "",
        description: "",
        reference_number: "",
      },
      {
        id: "3564379000000185001",
        date: "2026-11-23",
        entry_type: "customer_receipt",
        direction: "opening",
        amount_inr: 10200,
        account_name: "Rohit Wallet",
        category_or_offset: "Opening Balance",
        party_name: "",
        description: "",
        reference_number: "",
      },
    ];

    mockApiFetch.mockImplementation(async (path) => {
      const s = String(path);
      if (s.includes("q=jiten")) {
        return {
          transactions: [initialRows[1]],
          total_matched: 1,
          truncated: false,
          total_in_inr: 0,
          total_out_inr: 2000,
          pending_matches: [],
        };
      }
      return {
        transactions: initialRows,
        total_matched: initialRows.length,
        truncated: false,
        total_in_inr: 0,
        total_out_inr: 2497,
        pending_matches: [],
      };
    });

    render(<MunimPortal munimData={MUNIM_FIXTURE} onRefresh={vi.fn()} onOpenNeedsInfo={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /Ledger \/ Passbook/i }));

    await waitFor(() => {
      expect(screen.getAllByText(/Opening Balance/i).length).toBeGreaterThan(0);
    });

    const searchInput = screen.getByPlaceholderText(/Search Party \/ Worker/i);
    fireEvent.change(searchInput, { target: { value: "jiten" } });
    fireEvent.click(screen.getByRole("button", { name: /^Filter$/i }));

    await waitFor(() => {
      expect(screen.getByText("Jeetu")).toBeInTheDocument();
      expect(screen.queryAllByText(/Opening Balance/i)).toHaveLength(0);
    });
  });

  it("renders Pending Confirmation strip in MunimLedgerTab and triggers Needs Info callback", () => {
    const onOpenNeedsInfo = vi.fn();
    render(
      <MunimLedgerTab
        ledgerSearch="lalit"
        setLedgerSearch={vi.fn()}
        activeSearch="lalit"
        onSubmitSearch={vi.fn((e) => e.preventDefault())}
        onClearSearch={vi.fn()}
        ledgerAccount=""
        onSelectAccount={vi.fn()}
        accounts={MUNIM_FIXTURE.payment_accounts}
        ledgerLoading={false}
        onRefresh={vi.fn()}
        ledgerType=""
        onSelectType={vi.fn()}
        ledgerPreset="current_fy"
        onSelectPreset={vi.fn()}
        ledgerDateFrom="2026-04-01"
        ledgerDateTo="2027-03-31"
        ledgerRows={[]}
        ledgerMeta={{ total_matched: 0, truncated: false, total_in_inr: 0, total_out_inr: 0 }}
        ledgerPending={[
          {
            goal_id: "g-lalit",
            date: "2026-12-02",
            status: "awaiting_confirmation",
            party_name: "Lalit Ji",
            amount_inr: 15000,
            account_name: "Axis Bank",
            category_or_offset: "salary_wages",
            description: "Salary advance",
          },
        ]}
        ledgerError=""
        onOpenNeedsInfo={onOpenNeedsInfo}
      />
    );

    expect(screen.getByText(/Pending Confirmation · Not yet in Zoho \(1\)/i)).toBeInTheDocument();
    expect(screen.getByText("Lalit Ji")).toBeInTheDocument();
    expect(screen.getByText(/₹15,000/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Open Needs Info/i }));
    expect(onOpenNeedsInfo).toHaveBeenCalledTimes(1);
  });

  it("includes matching Completed orders during All Active search while keeping Pre-Prod scoped", () => {
    render(
      <AllOrdersBoard
        lookups={{
          pipeline_stages: [
            { code: "lead", label: "Lead" },
            { code: "completed", label: "Completed" },
          ],
          material_stages: [],
        }}
        people={[]}
        orders={[
          {
            id: "ord-1",
            project_code: "PRJ-101",
            customer_name: "Ambure Ji",
            site_area_landmark: "Jaipur",
            rough_scope: "Kitchen",
            status: "active",
            pipeline_stage: "lead",
            material_stage: "not_started",
            payment_stage: "advance_pending",
            items: [],
            item_materials: [],
          },
          {
            id: "ord-2",
            project_code: "PRJ-090",
            customer_name: "Sharma Ji",
            site_area_landmark: "Beawar",
            rough_scope: "Wardrobe",
            status: "completed",
            pipeline_stage: "completed",
            material_stage: "all_in_shop",
            payment_stage: "payment_complete",
            items: [],
            item_materials: [],
          },
        ]}
        selectedOrderId={null}
        onSelectOrder={vi.fn()}
        onMutated={vi.fn()}
      />
    );

    expect(screen.getByText("Ambure Ji")).toBeInTheDocument();
    expect(screen.queryByText("Sharma Ji")).not.toBeInTheDocument();

    const searchBox = screen.getByPlaceholderText(/Search customer, city/i);
    fireEvent.change(searchBox, { target: { value: "Sharma Beawar" } });

    expect(screen.getByText("Sharma Ji")).toBeInTheDocument();
    expect(screen.queryByText("Ambure Ji")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Pre-Prod/i }));
    expect(screen.queryByText("Sharma Ji")).not.toBeInTheDocument();
  });
});
