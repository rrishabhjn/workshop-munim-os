import { fireEvent, render, screen, within } from "@testing-library/react";
import { vi } from "vitest";
import MunimPortal from "../components/MunimPortal";
import OwnerPulseTab from "../components/munim/OwnerPulseTab";

vi.mock("../lib/api", () => ({
  apiFetch: vi.fn().mockResolvedValue({}),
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

const BASE_MUNIM_DATA = {
  payment_accounts: [
    {
      id: "pa-cash",
      code: "cash_galla",
      display_name: "Shop Cash Galla",
      account_kind: "cash_galla",
      cached_balance_inr: 45000,
    },
    {
      id: "pa-axis",
      code: "axis",
      display_name: "Axis Bank",
      account_kind: "bank",
      cached_balance_inr: 325000,
    },
  ],
  project_pnl: [
    {
      project_id: "prj-1",
      project_code: "PRJ-101",
      customer_name: "Zoya Khan",
      quoted_total: 500000,
      effective_order_total: 500000,
      order_total_source: "quoted",
      total_revenue: 100000,
      total_cost: 50000,
      balance_pending: 400000,
      net_profit: 50000,
    },
  ],
  accounts_receivable: {
    total_receivable_inr: 475000,
    order_count: 2,
    customer_count: 2,
    overdue_count: 1,
    items: [
      {
        project_id: "prj-1",
        project_code: "PRJ-101",
        customer_name: "Zoya Khan",
        area_landmark: "Ajmer",
        aliases: [],
        status: "active",
        pipeline_stage: "execution",
        payment_stage: "partial_paid",
        promised_delivery_date: "2026-11-28",
        is_delivery_overdue: true,
        days_past_delivery: 7,
        quoted_total: 500000,
        items_total_inr: 0,
        effective_order_total: 500000,
        order_total_source: "quoted",
        priced_items_count: 0,
        total_items_count: 0,
        is_items_pricing_partial: false,
        received_total: 100000,
        balance_pending: 400000,
      },
      {
        project_id: "prj-2",
        project_code: "PRJ-102",
        customer_name: "Aakash Prajapati",
        area_landmark: "Beawar",
        aliases: [],
        status: "completed",
        pipeline_stage: "completed",
        payment_stage: "advance_in",
        promised_delivery_date: "2026-12-20",
        is_delivery_overdue: false,
        days_past_delivery: 0,
        quoted_total: 0,
        items_total_inr: 100000,
        effective_order_total: 100000,
        order_total_source: "items_sum",
        priced_items_count: 2,
        total_items_count: 2,
        is_items_pricing_partial: false,
        received_total: 25000,
        balance_pending: 75000,
      },
    ],
  },
  accounts_payable: {
    total_payable_inr: 95000,
    open_bill_count: 3,
    vendor_count: 2,
    overdue_bill_count: 1,
    overdue_total_inr: 40000,
    has_more_zoho: false,
    zoho_enabled: true,
    error: null,
    vendors: [
      {
        vendor_key: "zoho:zv-rp",
        vendor_id: "zv-rp",
        vendor_name: "R P Wood",
        vendor_kind: "supplier",
        specialty: "Plywood",
        aliases: [],
        open_bill_count: 2,
        overdue_bill_count: 1,
        total_payable_inr: 75000,
        overdue_total_inr: 40000,
        oldest_bill_date: "2026-11-10",
        bills: [
          {
            bill_id: "b-1",
            bill_number: "INV-101",
            vendor_name: "R P Wood",
            date: "2026-11-10",
            due_date: "2026-11-25",
            total_inr: 60000,
            balance_inr: 40000,
            paid_inr: 20000,
            is_overdue: true,
            days_overdue: 10,
            age_days: 25,
            status: "overdue",
            notes: "18mm HDHMR batch",
          },
          {
            bill_id: "b-2",
            bill_number: "INV-102",
            vendor_name: "R P Wood",
            date: "2026-11-28",
            due_date: "2026-12-20",
            total_inr: 50000,
            balance_inr: 35000,
            paid_inr: 15000,
            is_overdue: false,
            days_overdue: 0,
            age_days: 7,
            status: "partially_paid",
            notes: "Laminates",
          },
        ],
      },
      {
        vendor_key: "zoho:zv-abh",
        vendor_id: "zv-abh",
        vendor_name: "Abhinandan Associates",
        vendor_kind: "contractor",
        specialty: "Glasswork",
        aliases: [],
        open_bill_count: 1,
        overdue_bill_count: 0,
        total_payable_inr: 20000,
        overdue_total_inr: 0,
        oldest_bill_date: "2026-12-01",
        bills: [
          {
            bill_id: "b-3",
            bill_number: "AB-09",
            vendor_name: "Abhinandan Associates",
            date: "2026-12-01",
            due_date: "2026-12-18",
            total_inr: 20000,
            balance_inr: 20000,
            paid_inr: 0,
            is_overdue: false,
            days_overdue: 0,
            age_days: 4,
            status: "open",
            notes: "Toughened glass",
          },
        ],
      },
    ],
    bills: [
      {
        bill_id: "b-1",
        bill_number: "INV-101",
        vendor_name: "R P Wood",
        date: "2026-11-10",
        due_date: "2026-11-25",
        total_inr: 60000,
        balance_inr: 40000,
        paid_inr: 20000,
        is_overdue: true,
        days_overdue: 10,
        age_days: 25,
        status: "overdue",
        notes: "18mm HDHMR batch",
      },
      {
        bill_id: "b-2",
        bill_number: "INV-102",
        vendor_name: "R P Wood",
        date: "2026-11-28",
        due_date: "2026-12-20",
        total_inr: 50000,
        balance_inr: 35000,
        paid_inr: 15000,
        is_overdue: false,
        days_overdue: 0,
        age_days: 7,
        status: "partially_paid",
        notes: "Laminates",
      },
      {
        bill_id: "b-3",
        bill_number: "AB-09",
        vendor_name: "Abhinandan Associates",
        date: "2026-12-01",
        due_date: "2026-12-18",
        total_inr: 20000,
        balance_inr: 20000,
        paid_inr: 0,
        is_overdue: false,
        days_overdue: 0,
        age_days: 4,
        status: "open",
        notes: "Toughened glass",
      },
    ],
  },
  customers: [],
  vendors: [],
  people: [],
  needs_info: [],
};

describe("Owner Pulse Accounts Receivable & Accounts Payable", () => {
  it("renders inline AR open by default without Customer Debtors P&L or drawer overlay, with sort and search", () => {
    render(<MunimPortal munimData={BASE_MUNIM_DATA} onRefresh={vi.fn()} />);

    // Customer Debtors & Order P&L + Cost/Net Profit + drawer overlay removed
    expect(screen.queryByText(/Customer Debtors/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Cost:/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Net:/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    const arCard = screen.getByRole("button", { name: /Accounts Receivable/i });
    const apCard = screen.getByRole("button", { name: /Accounts Payable/i });
    expect(arCard).toHaveAttribute("aria-pressed", "true");
    expect(apCard).toHaveAttribute("aria-pressed", "false");
    expect(within(arCard).getByText("₹4,75,000")).toBeInTheDocument();
    expect(within(arCard).getByText(/2 confirmed orders • 2 customers/i)).toBeInTheDocument();
    expect(within(apCard).getByText("₹95,000")).toBeInTheDocument();
    expect(within(apCard).getByText(/3 open bills • 2 vendors/i)).toBeInTheDocument();

    // Inline AR panel is already rendered below the cards
    const panel = screen.getByRole("region", { name: /Accounts Receivable List/i });
    expect(within(panel).getByText("#PRJ-101")).toBeInTheDocument();
    expect(within(panel).getByText("Overdue · 7d past")).toBeInTheDocument();
    expect(within(panel).getByText("Items Est.")).toBeInTheDocument();
    expect(within(panel).getByText(/From Items: ₹1,00,000/i)).toBeInTheDocument();

    // Verify strictly read-only rows (no Passbook / WhatsApp / Record Payment buttons)
    expect(within(panel).queryByText(/View Passbook/i)).not.toBeInTheDocument();
    expect(within(panel).queryByText(/Copy Reminder/i)).not.toBeInTheDocument();
    expect(within(panel).queryByText(/Record Payment/i)).not.toBeInTheDocument();

    // Sort by Customer A -> Z puts Aakash Prajapati before Zoya Khan
    const sortSelect = within(panel).getByLabelText("Sort list");
    fireEvent.change(sortSelect, { target: { value: "customer_asc" } });
    const textOrder = panel.textContent || "";
    expect(textOrder.indexOf("Aakash Prajapati")).toBeLessThan(
      textOrder.indexOf("Zoya Khan")
    );

    // Search filters to PRJ-102
    fireEvent.change(
      within(panel).getByPlaceholderText(/Search customer, #order code/i),
      { target: { value: "PRJ-102" } }
    );
    expect(within(panel).getByText("Aakash Prajapati")).toBeInTheDocument();
    expect(within(panel).queryByText("Zoya Khan")).not.toBeInTheDocument();

    // Switching to Accounts Payable clears search automatically
    fireEvent.click(apCard);
    expect(apCard).toHaveAttribute("aria-pressed", "true");
    expect(arCard).toHaveAttribute("aria-pressed", "false");
    const apPanel = screen.getByRole("region", { name: /Accounts Payable List/i });
    expect(
      within(apPanel).getByPlaceholderText(/Search vendor, bill #/i)
    ).toHaveValue("");
  });

  it("switches to inline AP view, expands vendor bills, toggles All Open Bills, sorts, searches, and switches back to AR", () => {
    render(<MunimPortal munimData={BASE_MUNIM_DATA} onRefresh={vi.fn()} />);

    const arCard = screen.getByRole("button", { name: /Accounts Receivable/i });
    const apCard = screen.getByRole("button", { name: /Accounts Payable/i });
    fireEvent.click(apCard);

    const panel = screen.getByRole("region", { name: /Accounts Payable List/i });

    // By Vendor view shows grouped vendor cards
    const rpBtn = within(panel).getByRole("button", { name: /R P Wood/i });
    expect(rpBtn).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(rpBtn);
    expect(rpBtn).toHaveAttribute("aria-expanded", "true");
    expect(within(panel).getByText("#INV-101")).toBeInTheDocument();
    expect(within(panel).getByText("Overdue · 10d")).toBeInTheDocument();
    expect(within(panel).getByText("of ₹60,000")).toBeInTheDocument();

    // Search by bill number auto-expands matching bill inside By Vendor view
    fireEvent.click(rpBtn); // collapse first
    fireEvent.change(
      within(panel).getByPlaceholderText(/Search vendor, bill #/i),
      { target: { value: "INV-101" } }
    );
    expect(within(panel).getByText("#INV-101")).toBeInTheDocument();
    expect(within(panel).queryByText("Abhinandan Associates")).not.toBeInTheDocument();

    // Clear search and toggle to All Open Bills (assert 44px touch targets)
    fireEvent.click(within(panel).getByLabelText("Clear search"));
    const byVendorBtn = within(panel).getByRole("button", { name: /By Vendor/i });
    const allOpenBillsBtn = within(panel).getByRole("button", { name: /All Open Bills/i });
    expect(byVendorBtn.className).toContain("min-h-[44px]");
    expect(allOpenBillsBtn.className).toContain("min-h-[44px]");
    fireEvent.click(allOpenBillsBtn);
    expect(within(panel).getByText("#AB-09")).toBeInTheDocument();

    // Sort by Vendor A -> Z puts Abhinandan Associates before R P Wood
    fireEvent.change(within(panel).getByLabelText("Sort list"), {
      target: { value: "vendor_asc" },
    });
    const billsText = panel.textContent || "";
    expect(billsText.indexOf("Abhinandan Associates")).toBeLessThan(
      billsText.indexOf("R P Wood")
    );

    // Switch back to AR card
    fireEvent.click(arCard);
    expect(arCard).toHaveAttribute("aria-pressed", "true");
    expect(
      screen.getByRole("region", { name: /Accounts Receivable List/i })
    ).toBeInTheDocument();
  });

  it("handles Zoho offline and error states gracefully on Owner Pulse and inline AP panel", () => {
    const { rerender } = render(
      <OwnerPulseTab
        cashGalla={[]}
        floats={[]}
        banks={[]}
        pnlRows={[]}
        openLedgerForAccount={vi.fn()}
        accountsReceivable={{ total_receivable_inr: 0, order_count: 0, customer_count: 0, overdue_count: 0, items: [] }}
        accountsPayable={{
          total_payable_inr: 0,
          open_bill_count: 0,
          vendor_count: 0,
          overdue_bill_count: 0,
          zoho_enabled: false,
          error: null,
          vendors: [],
          bills: [],
        }}
      />
    );
    expect(screen.getByText(/Connect Zoho Books to view open bills/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Accounts Payable/i }));
    expect(screen.getByText(/Zoho Books is not connected yet/i)).toBeInTheDocument();

    rerender(
      <MunimPortal
        munimData={{
          ...BASE_MUNIM_DATA,
          accounts_payable: {
            total_payable_inr: 0,
            open_bill_count: 0,
            vendor_count: 0,
            overdue_bill_count: 0,
            zoho_enabled: true,
            error: "Zoho /bills HTTP 500",
            vendors: [],
            bills: [],
          },
        }}
        onRefresh={vi.fn()}
      />
    );
    const apCard = screen.getByRole("button", { name: /Accounts Payable/i });
    expect(within(apCard).getByText("—")).toBeInTheDocument();
    expect(within(apCard).getByText(/Unable to fetch open bills from Zoho/i)).toBeInTheDocument();

    fireEvent.click(apCard);
    expect(screen.getByText(/Could not load Zoho open bills: Zoho \/bills HTTP 500/i)).toBeInTheDocument();
  });
});
