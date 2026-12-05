import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import AgentCommandBar from "../components/AgentCommandBar";
import StockLedgerTab from "../components/inventory/StockLedgerTab";
import MunimLedgerTab from "../components/munim/MunimLedgerTab";
import ReceivablesPayablesPanel from "../components/munim/ReceivablesPayablesPanel";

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

describe("Vendor invoice & receipt attachment previews", () => {
  let blobSeq = 0;

  beforeEach(() => {
    mockApiFetch.mockReset();
    blobSeq = 0;
    URL.createObjectURL = vi.fn(() => `blob:test-${++blobSeq}`);
    URL.revokeObjectURL = vi.fn();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  test("Munim Accounts Payable opens PDF invoice modal in both vendor and flat bill views", async () => {
    mockApiFetch.mockResolvedValue(
      new Blob(["%PDF-1.4"], { type: "application/pdf" })
    );

    render(
      <ReceivablesPayablesPanel
        activeTab="payables"
        accountsPayable={{
          total_payable_inr: 45000,
          open_bill_count: 2,
          vendor_count: 1,
          overdue_bill_count: 0,
          zoho_enabled: true,
          error: null,
          vendors: [
            {
              vendor_key: "zoho:zv-1",
              vendor_name: "R P Wood",
              open_bill_count: 2,
              overdue_bill_count: 0,
              total_payable_inr: 45000,
              bills: [
                {
                  bill_id: "b-with-pdf",
                  bill_number: "RP-101",
                  vendor_name: "R P Wood",
                  date: "2026-12-01",
                  total_inr: 30000,
                  balance_inr: 30000,
                  status: "open",
                  attachment_paths: ["supplier_bills/rp_101.pdf"],
                },
                {
                  bill_id: "b-no-pdf",
                  bill_number: "RP-102",
                  vendor_name: "R P Wood",
                  date: "2026-12-02",
                  total_inr: 15000,
                  balance_inr: 15000,
                  status: "open",
                  attachment_paths: [],
                },
              ],
            },
          ],
          bills: [
            {
              bill_id: "b-with-pdf",
              bill_number: "RP-101",
              vendor_name: "R P Wood",
              date: "2026-12-01",
              total_inr: 30000,
              balance_inr: 30000,
              status: "open",
              attachment_paths: ["supplier_bills/rp_101.pdf"],
            },
            {
              bill_id: "b-no-pdf",
              bill_number: "RP-102",
              vendor_name: "R P Wood",
              date: "2026-12-02",
              total_inr: 15000,
              balance_inr: 15000,
              status: "open",
              attachment_paths: [],
            },
          ],
        }}
      />
    );

    // Expand vendor accordion
    fireEvent.click(screen.getByRole("button", { name: /R P Wood/i }));
    const pdfBtns = screen.getAllByRole("button", { name: /Bill PDF/i });
    expect(pdfBtns).toHaveLength(1);

    fireEvent.click(pdfBtns[0]);
    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/api/media/content?path=supplier_bills%2Frp_101.pdf",
        { responseType: "blob" }
      );
    });

    const dialog = await screen.findByRole("dialog");
    expect(dialog).toBeInTheDocument();
    expect(screen.getByTitle("rp_101.pdf")).toHaveAttribute("src", "blob:test-1");
    const openBtns = screen.getAllByRole("button", { name: /^Open in New Tab$/i });
    expect(openBtns.length).toBeGreaterThanOrEqual(1);
    expect(openBtns[0]).toBeEnabled();
    expect(screen.getByRole("link", { name: /Download/i })).toHaveAttribute(
      "download",
      "rp_101.pdf"
    );

    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /All Open Bills/i }));
    expect(screen.getAllByRole("button", { name: /^Bill PDF$/i })).toHaveLength(1);
  });

  test("Munim Ledger renders attachments on Zoho & Pending rows with multi-file switcher", async () => {
    mockApiFetch
      .mockResolvedValueOnce(new Blob(["img1"], { type: "image/webp" }))
      .mockResolvedValueOnce(new Blob(["%PDF"], { type: "application/pdf" }));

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
        ledgerPending={[
          {
            goal_id: "g-pend-1",
            status: "awaiting_confirmation",
            date: "2026-12-05",
            party_name: "Pending Plywood",
            amount_inr: 12000,
            attachment_paths: ["supplier_bills/pending_only.pdf"],
          },
        ]}
        ledgerRows={[
          {
            id: "ze-1",
            date: "2026-12-04",
            entry_type: "expense",
            direction: "out",
            amount_inr: 5400,
            party_name: "Shree Hardware",
            category_or_offset: "Raw Materials",
            account_name: "Axis Bank",
            attachment_paths: [
              "supplier_bills/bill_p1.webp",
              "supplier_bills/bill_p2.pdf",
            ],
          },
        ]}
      />
    );

    expect(screen.getByRole("button", { name: /Bill PDF/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Bills \(2\)/i }));

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/api/media/content?path=supplier_bills%2Fbill_p1.webp",
        { responseType: "blob" }
      );
    });
    expect(await screen.findByAltText("bill_p1.webp")).toHaveAttribute(
      "src",
      "blob:test-1"
    );

    fireEvent.click(screen.getByRole("button", { name: "File 2" }));
    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/api/media/content?path=supplier_bills%2Fbill_p2.pdf",
        { responseType: "blob" }
      );
    });
    expect(await screen.findByTitle("bill_p2.pdf")).toHaveAttribute(
      "src",
      "blob:test-2"
    );
  });

  test("Needs Info drawer goal card previews uploaded vendor invoice before confirmation", async () => {
    mockApiFetch.mockImplementation(async (url) => {
      if (String(url).startsWith("/api/agent/needs-info")) {
        return [
          {
            goal_id: "g-ni-1",
            status: "awaiting_confirmation",
            summary_title: "Vendor Bill: Gupta Laminates",
            pending_prompt: "Confirm ₹24,000 open bill?",
            collected_slots: {
              operation_kind: "supplier_draft_bill",
              party_name: "Gupta Laminates",
              amount_inr: 24000,
              uploaded_gcs_paths: ["supplier_bills/gupta_bill.pdf"],
            },
          },
        ];
      }
      if (String(url).startsWith("/api/media/content")) {
        return new Blob(["%PDF-1.4"], { type: "application/pdf" });
      }
      return {};
    });

    render(
      <AgentCommandBar
        domainScope="munim"
        paymentAccounts={[]}
        needsInfo={[]}
        showNeedsInfo={true}
        onCloseNeedsInfo={vi.fn()}
        onAfterAgentMutation={vi.fn()}
      />
    );

    await screen.findByText("Vendor Bill: Gupta Laminates");
    const btn = screen.getByRole("button", { name: /^Bill PDF$/i });
    fireEvent.click(btn);

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/api/media/content?path=supplier_bills%2Fgupta_bill.pdf",
        { responseType: "blob" }
      );
    });
    expect(await screen.findByTitle("gupta_bill.pdf")).toBeInTheDocument();
  });

  test("Stock Ledger shows attachment button only on movements with uploaded docs", async () => {
    mockApiFetch.mockResolvedValue(
      new Blob(["%PDF-1.4"], { type: "application/pdf" })
    );

    render(
      <StockLedgerTab
        filteredMovements={[
          {
            id: "mv-1",
            created_at: "2026-12-04T10:00:00Z",
            movement_type: "stock_load",
            material_label: "18mm HDHMR Board",
            category_label: "Ply / Wood",
            qty_delta: 10,
            unit: "sheets",
            total_inr: 18500,
            vendor_name: "R P Wood",
            invoice_no: "INV-88",
            zoho_sync_status: "synced",
            attachment_paths: ["supplier_bills/hdhmr_inv_88.pdf"],
          },
          {
            id: "mv-2",
            created_at: "2026-12-03T10:00:00Z",
            movement_type: "count_adjust",
            material_label: "Fevicol SH",
            category_label: "Polish / Adhesive",
            qty_delta: -1,
            unit: "kg",
            total_inr: 320,
            zoho_sync_status: "synced",
            attachment_paths: [],
          },
        ]}
        ledgerSearch=""
        setLedgerSearch={vi.fn()}
        openingPendingOnly={false}
        setOpeningPendingOnly={vi.fn()}
        ratePendingOnly={false}
        setRatePendingOnly={vi.fn()}
        openingBalance={{ movement_count: 0 }}
        kpis={{ rate_pending_count: 0 }}
        accounts={[]}
        busyKey=""
        onOpenOrder={vi.fn()}
        setModalErr={vi.fn()}
        setRateModal={vi.fn()}
        handleUndoMovement={vi.fn()}
      />
    );

    const btns = screen.getAllByRole("button", { name: /Bill PDF/i });
    expect(btns).toHaveLength(1);
    fireEvent.click(btns[0]);

    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/api/media/content?path=supplier_bills%2Fhdhmr_inv_88.pdf",
        { responseType: "blob" }
      );
    });
    expect(await screen.findByTitle("hdhmr_inv_88.pdf")).toBeInTheDocument();
  });
});
