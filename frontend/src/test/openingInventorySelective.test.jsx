import { fireEvent, render, screen } from "@testing-library/react";
import { vi } from "vitest";
import AttributeAndCountModals from "../components/inventory/AttributeAndCountModals";
import StockLedgerTab from "../components/inventory/StockLedgerTab";

describe("Selective Opening Inventory UI (StockLedgerTab & Count Modal)", () => {
  it("shows single-line Undo on opening_pending rows, Undo Bill (N) on live Zoho rows, and (bill: X) tag on edited qty", () => {
    const onUndo = vi.fn();
    const movements = [
      {
        id: "mv-open-1",
        created_at: "2025-12-01T10:00:00Z",
        movement_type: "stock_load",
        material_label: "18mm HDHMR",
        category_label: "Ply / Wood",
        qty_delta: 4,
        original_invoice_qty: 10,
        unit: "sheets",
        total_inr: 4000,
        settlement_mode: "opening_balance",
        opening_supplier_name: "Patel Plywood",
        invoice_no: "OP-10",
        zoho_sync_status: "opening_pending",
        batch_active_count: 3,
        undo_scope: "line",
        can_undo: true,
        is_undone: false,
        attachment_paths: [],
      },
      {
        id: "mv-live-1",
        created_at: "2025-12-02T10:00:00Z",
        movement_type: "stock_load",
        material_label: "Fevicol SH",
        category_label: "Polish / Adhesive",
        qty_delta: 5,
        unit: "kg",
        total_inr: 1500,
        settlement_mode: "vendor_udhaar",
        vendor_name: "Navkar Traders",
        zoho_sync_status: "synced",
        batch_active_count: 3,
        undo_scope: "batch",
        can_undo: true,
        is_undone: false,
        attachment_paths: [],
      },
    ];

    render(
      <StockLedgerTab
        filteredMovements={movements}
        ledgerSearch=""
        setLedgerSearch={vi.fn()}
        openingPendingOnly={false}
        setOpeningPendingOnly={vi.fn()}
        ratePendingOnly={false}
        setRatePendingOnly={vi.fn()}
        openingBalance={{ movement_count: 1 }}
        kpis={{ rate_pending_count: 0 }}
        accounts={[]}
        busyKey=""
        onOpenOrder={vi.fn()}
        setModalErr={vi.fn()}
        setRateModal={vi.fn()}
        handleUndoMovement={onUndo}
      />
    );

    expect(screen.getByText("(bill: 10)")).toBeInTheDocument();
    const openUndoBtn = screen.getByRole("button", { name: /^Undo$/i });
    expect(openUndoBtn).toHaveAttribute("title", "Undo only this line");
    const liveUndoBtn = screen.getByRole("button", { name: /Undo Bill \(3\)/i });
    expect(liveUndoBtn).toHaveAttribute("title", "Reverts all 3 lines in this bill");

    fireEvent.click(openUndoBtn);
    expect(onUndo).toHaveBeenCalledWith(movements[0]);
  });

  it("shows Remove from Opening and no-negative-row helper text when opening count is 0", () => {
    const setCountModal = vi.fn();
    render(
      <AttributeAndCountModals
        attrModal={null}
        setAttrModal={vi.fn()}
        countModal={{
          sku: {
            id: "sku-1",
            name: "18mm HDHMR",
            unit: "sheets",
            on_hand_qty: 10,
            avg_unit_cost_inr: 1000,
            last_purchase_rate_inr: 1000,
          },
          actual_qty: "0",
          adjust_mode: "opening_balance",
          notes: "",
        }}
        setCountModal={setCountModal}
        modalErr=""
        busyKey=""
        items={[]}
        activeOrders={[]}
        openOrderMaterialsByProject={{}}
        onSubmitAttribute={vi.fn()}
        onSubmitCountAdjust={vi.fn()}
      />
    );

    expect(
      screen.getByRole("button", { name: /Remove from Opening/i })
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Removes this item's pending opening entry cleanly \(no negative ledger row\)\./i)
    ).toBeInTheDocument();
  });
});
