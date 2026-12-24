import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import LoadStockModal from "../components/inventory/LoadStockModal";
import StockLedgerTab from "../components/inventory/StockLedgerTab";
import DirectoryEditModal from "../components/munim/DirectoryEditModal";
import {
  computeLoadPricingPreview,
  getDefaultLoadSplitFreight,
} from "../components/inventory/inventoryPricing";
import { emptyLoadLine } from "../components/inventory/inventoryUtils";

describe("Inventory split & freight pricing helper", () => {
  it("computes 50/50, 60/40, 40/60, exact cash ₹, and proportional freight", () => {
    const res50 = computeLoadPricingPreview(
      [{ quantity: 1, unit_rate_inr: 100, gst_pct: 18 }],
      { billSplitPct: 50, externalFreightInr: 20 }
    );
    expect(res50.perLine[0].billed_inr).toBe(118);
    expect(res50.perLine[0].cash_addon_inr).toBe(100);
    expect(res50.perLine[0].external_freight_share_inr).toBe(20);
    expect(res50.perLine[0].final_unit_rate_inr).toBe(238);

    const res60 = computeLoadPricingPreview(
      [{ quantity: 1, unit_rate_inr: 120, gst_pct: 18 }],
      { billSplitPct: 60 }
    );
    expect(res60.totals.cash_addon_total_inr).toBe(80);
    expect(res60.totals.supplier_bill_total_inr).toBe(221.6);

    const res40 = computeLoadPricingPreview(
      [{ quantity: 1, unit_rate_inr: 80, gst_pct: 18 }],
      { billSplitPct: 40 }
    );
    expect(res40.totals.cash_addon_total_inr).toBe(120);
    expect(res40.totals.supplier_bill_total_inr).toBe(214.4);

    const resCash = computeLoadPricingPreview(
      [
        { quantity: 1, unit_rate_inr: 100, gst_pct: 0 },
        { quantity: 1, unit_rate_inr: 100, gst_pct: 0 },
        { quantity: 1, unit_rate_inr: 100, gst_pct: 0 },
      ],
      { cashAddonInr: 100, externalFreightInr: 10 }
    );
    expect(resCash.totals.cash_addon_total_inr).toBe(100);
    expect(resCash.totals.external_freight_total_inr).toBe(10);
    expect(resCash.totals.final_landed_total_inr).toBe(410);

    // 100% full bill with 0% GST preserves existing manual behavior
    const res100 = computeLoadPricingPreview(
      [{ quantity: 2, unit_rate_inr: 500, gst_pct: 0 }],
      { billSplitPct: 100 }
    );
    expect(res100.totals.has_split).toBe(false);
    expect(res100.totals.final_landed_total_inr).toBe(1000);
  });
});

describe("Split & freight UI components", () => {
  it("auto-fills vendor default split and switches GST to 18% in LoadStockModal", () => {
    const accounts = [{ id: "acc-cash", code: "cash_galla", display_name: "Cash Galla" }];
    const vendors = [
      { id: "v-50", canonical_name: "Kaveri Ply", default_bill_split_pct: 50 },
    ];
    let state = {
      settlement_mode: "paid_now",
      payment_account_id: "acc-cash",
      vendor_id: "",
      vendor_name: "",
      invoice_no: "",
      txn_date: "",
      notes: "",
      ...getDefaultLoadSplitFreight(accounts),
      lines: [{ ...emptyLoadLine("stock"), quantity: "1", unit_rate_inr: "100" }],
    };
    const setLoadModal = (updater) => {
      state = typeof updater === "function" ? updater(state) : updater;
    };
    const { rerender } = render(
      <LoadStockModal
        loadModal={state}
        setLoadModal={setLoadModal}
        modalErr=""
        busyKey=""
        items={[]}
        categories={[{ code: "ply_wood", label: "Ply / Wood" }]}
        accounts={accounts}
        vendors={vendors}
        activeOrders={[]}
        openOrderMaterialsByProject={{}}
        updateLoadLine={() => {}}
        onSubmit={(e) => e.preventDefault()}
      />
    );
    const selects = screen.getAllByRole("combobox");
    const vendorSelect = selects.find((el) =>
      Array.from(el.options).some((opt) => opt.text.includes("Kaveri Ply"))
    );
    fireEvent.change(vendorSelect, { target: { value: "v-50" } });
    expect(state.bill_split_pct).toBe(50);
    expect(state.settlement_mode).toBe("vendor_udhaar");
    expect(state.lines[0].gst_pct).toBe("18");

    rerender(
      <LoadStockModal
        loadModal={state}
        setLoadModal={setLoadModal}
        modalErr=""
        busyKey=""
        items={[]}
        categories={[{ code: "ply_wood", label: "Ply / Wood" }]}
        accounts={accounts}
        vendors={vendors}
        activeOrders={[]}
        openOrderMaterialsByProject={{}}
        updateLoadLine={() => {}}
        onSubmit={(e) => e.preventDefault()}
      />
    );
    expect(screen.getByText(/Vendor default applied/i)).toBeTruthy();
    expect(screen.getByText(/Final ₹218/i)).toBeTruthy();
  });

  it("renders breakdown in StockLedgerTab only when canMunim is true", () => {
    const mov = {
      id: "m1",
      created_at: "2026-12-24T10:00:00Z",
      movement_type: "stock_load",
      material_label: "18mm Ply",
      category_label: "Ply / Wood",
      qty_delta: 1,
      unit: "sheets",
      total_inr: 238,
      zoho_sync_status: "synced",
      pricing_breakdown: {
        bill_split_pct: 50,
        split_label: "50/50",
        billed_landed_inr: 118,
        cash_addon_inr: 100,
        external_freight_inr: 20,
      },
    };
    const commonProps = {
      filteredMovements: [mov],
      ledgerSearch: "",
      setLedgerSearch: () => {},
      openingPendingOnly: false,
      setOpeningPendingOnly: () => {},
      ratePendingOnly: false,
      setRatePendingOnly: () => {},
      openingBalance: { movement_count: 0 },
      kpis: { rate_pending_count: 0 },
      accounts: [],
      busyKey: "",
      onOpenOrder: () => {},
      setModalErr: () => {},
      setRateModal: () => {},
      handleUndoMovement: () => {},
    };
    const { rerender } = render(<StockLedgerTab {...commonProps} canMunim={false} />);
    expect(screen.queryByText(/Cash ₹100/)).toBeNull();
    rerender(<StockLedgerTab {...commonProps} canMunim />);
    expect(screen.getByText(/50\/50 · Bill ₹118 \+ Cash ₹100 \+ Frt ₹20/)).toBeTruthy();
  });

  it("shows Default Bill / Cash Split selector in DirectoryEditModal for vendors", () => {
    const setEditingEntity = vi.fn();
    render(
      <DirectoryEditModal
        editingEntity={{
          kind: "vendor",
          id: "v1",
          canonical_name: "Kaveri Ply",
          vendor_kind: "supplier",
          specialty: "",
          phone: "",
          gstin: "",
          aliases_csv: "",
          notes: "",
          tracks_inventory: true,
          default_bill_split_pct: 50,
        }}
        setEditingEntity={setEditingEntity}
        confirmArchive={false}
        setConfirmArchive={() => {}}
        savingEdit={false}
        handleSaveEntityEdit={(e) => e.preventDefault()}
        handleArchiveEntity={() => {}}
      />
    );
    expect(screen.getByText(/Default Bill \/ Cash Split/i)).toBeTruthy();
  });
});
