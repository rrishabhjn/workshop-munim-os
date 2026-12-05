import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { vi } from "vitest";
import SiteLaborTab from "../components/SiteLaborTab";
import MasterDirectoryTab from "../components/munim/MasterDirectoryTab";
import MunimLedgerTab from "../components/munim/MunimLedgerTab";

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

function currentMonthIST() {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
  })
    .format(new Date())
    .slice(0, 7);
}

describe("Phase 4 UX Cleanup & Site Labor Monthly Payroll", () => {
  beforeEach(() => {
    mockApiFetch.mockReset();
  });

  it("renders 3 Site Labor sub-tabs, monthly payroll KPIs, expandable Zoho advances, and 2-step Void", async () => {
    const ym = currentMonthIST();
    mockApiFetch.mockImplementation((path) => {
      if (String(path).startsWith("/api/munim/site-labor")) {
        return Promise.resolve({
          month: ym,
          locked: false,
          lock_info: null,
          orders: [
            {
              id: "ord-1",
              project_code: "PRJ-41",
              customer_name: "Ambure Ji",
              status: "active",
            },
          ],
          salaried_people: [
            { id: "p-prakash", full_name: "Prakash Ji", monthly_salary_inr: 24000 },
          ],
          workers_summary: [
            {
              person_id: "p-prakash",
              full_name: "Prakash Ji",
              attributed_site_days: 2,
            },
          ],
          payroll_rows: [
            {
              person_id: "p-prakash",
              full_name: "Prakash Ji",
              hindi_name: "प्रकाश जी",
              is_attendance_tracked: true,
              monthly_salary_inr: 24000,
              hourly_rate_inr: 100,
              days_present: 20,
              paid_holidays: 1,
              absent_days: 1,
              absent_deduction_inr: 800,
              total_extra_minutes: 240,
              extra_hours_label: "+4h",
              extra_time_pay_inr: 400,
              gross_payable_inr: 23600,
              advances_paid_inr: 5000,
              advance_entries: [
                {
                  id: "exp-1",
                  date: `${ym}-12`,
                  amount_inr: 5000,
                  account_name: "RGB",
                  category_or_offset: "Staff Advance",
                  party_name: "Ruksar Proxy",
                  description: "Prakash advance payout",
                  attachment_paths: ["receipts/prakash.jpg"],
                },
              ],
              net_payable_inr: 18600,
              attributed_site_cogs_inr: 1600,
              attributed_site_days: 2,
              whatsapp_fnf_text: "*Prakash Ji*\n• Net Payable Due: *₹18,600*",
            },
            {
              person_id: "p-ansh",
              full_name: "Ansh",
              is_attendance_tracked: false,
              monthly_salary_inr: 20000,
              hourly_rate_inr: 83.33,
              days_present: 0,
              paid_holidays: 0,
              absent_days: 0,
              absent_deduction_inr: 0,
              total_extra_minutes: 0,
              extra_hours_label: "0m",
              extra_time_pay_inr: 0,
              gross_payable_inr: 20000,
              advances_paid_inr: 3000,
              advance_entries: [],
              net_payable_inr: 17000,
              attributed_site_cogs_inr: 0,
              attributed_site_days: 0,
              whatsapp_fnf_text: "*Ansh*\n• Net Payable Due: *₹17,000*",
            },
          ],
          payroll_totals: {
            worker_count: 2,
            total_gross_payable_inr: 43600,
            total_advances_paid_inr: 8000,
            total_net_payable_inr: 35600,
            total_site_cogs_inr: 1600,
          },
          advances_meta: { zoho_enabled: true, error: null },
          unposted_site_groups: [
            {
              group_key: "p-prakash::ord-1",
              person_id: "p-prakash",
              person_name: "Prakash Ji",
              project_id: "ord-1",
              project_code: "PRJ-41",
              customer_name: "Ambure Ji",
              days: 2,
              extra_hours: 1,
              worked_minutes: 1020,
              hourly_rate_inr: 100,
              estimated_cogs_inr: 1700,
              attendance_ids: ["att-1"],
            },
          ],
          taggable_attendance: [],
          allocations: [
            {
              id: "alloc-1",
              person_id: "p-prakash",
              person_name: "Prakash Ji",
              project_code: "PRJ-41",
              customer_name: "Ambure Ji",
              allocation_date: `${ym}-05`,
              days: 2,
              extra_hours: 0,
              rate_source: "monthly_salary",
              zoho_sync_status: "synced",
              total_inr: 1600,
              is_undone: false,
            },
          ],
        });
      }
      return Promise.resolve({ ok: true });
    });

    render(<SiteLaborTab people={[]} onMutated={vi.fn()} />);

    // Default Assign & Post shows ready-to-post group
    await waitFor(() => {
      expect(
        screen.getByText(/Ready to Post from Attendance Register \(1\)/i)
      ).toBeInTheDocument();
    });
    expect(screen.getByRole("button", { name: /Post Zoho COGS/i })).toBeInTheDocument();

    // Switch to Salary & Advances sub-tab
    fireEvent.click(screen.getByRole("button", { name: /Salary & Advances \(2\)/i }));
    await waitFor(() => {
      expect(screen.getByText(`Gross Payable (${ym})`)).toBeInTheDocument();
    });
    expect(screen.getByText(/₹43,600/)).toBeInTheDocument();
    expect(screen.getByText(/₹8,000/)).toBeInTheDocument();
    expect(screen.getByText(/₹35,600/)).toBeInTheDocument();
    expect(screen.getByText("Office")).toBeInTheDocument();

    // Shortcut banner reminds user of unposted groups while on Salary & Advances
    expect(
      screen.getByText(/1 tagged site group\(s\) ready to post to Zoho COGS/i)
    ).toBeInTheDocument();

    // Expand Prakash Ji advances row
    fireEvent.click(screen.getByRole("button", { name: /₹5,000 \(1\)/i }));
    await waitFor(() => {
      expect(screen.getByText(/Prakash advance payout/i)).toBeInTheDocument();
      expect(screen.getByText(/Payee: Ruksar Proxy/i)).toBeInTheDocument();
    });

    // Switch to Manual & History sub-tab & verify 2-step Void
    fireEvent.click(screen.getByRole("button", { name: /Manual & History \(1\)/i }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /^Void$/i })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /^Void$/i }));
    expect(screen.getByRole("button", { name: /Confirm Void/i })).toBeInTheDocument();
  });

  it("renders MunimLedgerTab mobile Filters toggle with active count badge and no Filter submit button", () => {
    render(
      <MunimLedgerTab
        ledgerSearch=""
        setLedgerSearch={vi.fn()}
        activeSearch=""
        onSubmitSearch={vi.fn((e) => e.preventDefault())}
        onClearSearch={vi.fn()}
        ledgerAccount="RGB"
        onSelectAccount={vi.fn()}
        accounts={[
          { id: "acc-rgb", display_name: "RGB" },
          { id: "acc-galla", display_name: "Cash Galla" },
        ]}
        ledgerLoading={false}
        onRefresh={vi.fn()}
        ledgerType=""
        onSelectType={vi.fn()}
        ledgerPreset="current_fy"
        onSelectPreset={vi.fn()}
        ledgerDateFrom="2026-04-01"
        ledgerDateTo="2027-03-31"
        onChangeDate={vi.fn()}
        ledgerRows={[
          {
            id: "tx-1",
            date: "2026-12-03",
            entry_type: "expense",
            direction: "out",
            amount_inr: 5000,
            account_name: "RGB",
            category_or_offset: "Salaries and Employee Wages",
            party_name: "Prakash Ji",
            description: "Advance",
            reference_number: "REF-12",
            attachment_paths: [],
          },
        ]}
        ledgerMeta={{ total_matched: 1, truncated: false, total_in_inr: 0, total_out_inr: 5000 }}
        ledgerPending={[]}
        ledgerError=""
        onOpenNeedsInfo={vi.fn()}
      />
    );

    const filterBtn = screen.getByRole("button", { name: /Filters \(1\)/i });
    expect(filterBtn).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("button", { name: /^Filter$/i })).not.toBeInTheDocument();

    fireEvent.click(filterBtn);
    expect(filterBtn).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("Prakash Ji")).toBeInTheDocument();
  });

  it("renders MasterDirectoryTab 4 sections and opens labeled + Add modal", () => {
    function Harness() {
      const [addMode, setAddMode] = useState("customer");
      const [vendorName, setVendorName] = useState("");
      const [custName, setCustName] = useState("");
      return (
        <MasterDirectoryTab
          addMode={addMode}
          setAddMode={setAddMode}
          vendorName={vendorName}
          setVendorName={setVendorName}
          vendorKind="supplier"
          setVendorKind={vi.fn()}
          vendorSpec=""
          setVendorSpec={vi.fn()}
          vendorPhone=""
          setVendorPhone={vi.fn()}
          vendorGstin=""
          setVendorGstin={vi.fn()}
          busyAddVendor={false}
          handleAddVendor={vi.fn(async () => true)}
          custName={custName}
          setCustName={setCustName}
          custArea=""
          setCustArea={vi.fn()}
          custPhone=""
          setCustPhone={vi.fn()}
          busyAddCustomer={false}
          handleAddCustomer={vi.fn(async () => true)}
          dirSearch=""
          setDirSearch={vi.fn()}
          filteredCustomers={[{ id: "c1", full_name: "Ambure Ji", area_landmark: "Jaipur" }]}
          filteredVendors={[{ id: "v1", canonical_name: "RP Wood", vendor_kind: "supplier" }]}
          filteredPeople={[{ id: "p1", full_name: "Prakash Ji", person_type: "salaried_karigar", is_active: true }]}
          openEditModal={vi.fn()}
          archiveQuery=""
          setArchiveQuery={vi.fn()}
          searchingArchive={false}
          handleSearchArchive={vi.fn()}
          archiveRows={[]}
        />
      );
    }

    render(<Harness />);

    expect(screen.getByRole("button", { name: /Customers \(1\)/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Vendors \(1\)/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Team \(1\)/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Legacy Bills/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^Add$/i }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getByText(/Customer Full Name/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Vendor \/ Contractor/i }));
    expect(screen.getByText(/Vendor Name/i)).toBeInTheDocument();
  });
});
