import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const mockApiFetch = vi.fn();

vi.mock("../lib/api", () => ({
  apiFetch: (...args) => mockApiFetch(...args),
  parseErrorMessage: (err, fallback) => err?.message || fallback,
}));

import RosterDrawer from "../components/RosterDrawer";
import ToastHost from "../components/ToastHost";
import OrderPipelineHeader from "../components/production/OrderPipelineHeader";
import DrawerShell from "../components/ui/DrawerShell";
import Field from "../components/ui/Field";
import ModalShell from "../components/ui/ModalShell";
import StatusBadge from "../components/ui/StatusBadge";
import SubNavTabs from "../components/ui/SubNavTabs";
import { toast } from "../lib/toast";

afterEach(() => {
  toast.clear();
  mockApiFetch.mockReset();
});

describe("Shared UI Primitives & Phase 3 Chrome", () => {
  it("SubNavTabs renders native buttons, marks current page, and triggers onChange", () => {
    const onChange = vi.fn();
    render(
      <SubNavTabs
        activeId="stock"
        onChange={onChange}
        tabs={[
          { id: "stock", label: "Workshop Stock (4)" },
          { id: "ledger", label: "Stock Ledger (2)" },
        ]}
      />
    );

    const stockBtn = screen.getByRole("button", { name: "Workshop Stock (4)" });
    const ledgerBtn = screen.getByRole("button", { name: "Stock Ledger (2)" });
    expect(stockBtn).toHaveAttribute("aria-current", "page");
    expect(ledgerBtn).not.toHaveAttribute("aria-current");

    fireEvent.click(ledgerBtn);
    expect(onChange).toHaveBeenCalledWith("ledger");
  });

  it("ModalShell handles Escape, backdrop dismiss, and form submit", () => {
    const onClose = vi.fn();
    const onSubmit = vi.fn((e) => e.preventDefault());
    render(
      <ModalShell open onClose={onClose} title="Sample Modal" onSubmit={onSubmit}>
        <button type="submit">Save Modal</button>
      </ModalShell>
    );

    const dialog = screen.getByRole("dialog", { name: "Sample Modal" });
    fireEvent.click(screen.getByRole("button", { name: "Save Modal" }));
    expect(onSubmit).toHaveBeenCalledTimes(1);

    fireEvent.keyDown(window, { key: "Escape" });
    fireEvent.click(dialog);
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("DrawerShell handles Escape and backdrop dismiss", () => {
    const onClose = vi.fn();
    render(
      <DrawerShell open onClose={onClose} title="Sample Drawer">
        <div>Drawer Content</div>
      </DrawerShell>
    );

    const dialog = screen.getByRole("dialog", { name: "Sample Drawer" });
    fireEvent.keyDown(window, { key: "Escape" });
    fireEvent.click(dialog.firstChild);
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("Field and StatusBadge render labels, hints, errors, and semantic tones", () => {
    render(
      <div>
        <Field label="Supplier Name" htmlFor="sup-name" required hint="Used on POs">
          <input id="sup-name" />
        </Field>
        <Field label="Amount" error="Amount is required">
          <input />
        </Field>
        <StatusBadge tone="neutral">Neutral</StatusBadge>
        <StatusBadge tone="attention">Attention</StatusBadge>
        <StatusBadge tone="done">Done</StatusBadge>
        <StatusBadge tone="alert">Alert</StatusBadge>
        <StatusBadge tone="brand">Brand</StatusBadge>
      </div>
    );

    expect(screen.getByLabelText(/Supplier Name/i)).toBeInTheDocument();
    expect(screen.getByText("Used on POs")).toBeInTheDocument();
    expect(screen.getByText("Amount is required")).toBeInTheDocument();
    expect(screen.getByText("Done")).toBeInTheDocument();
    expect(screen.getByText("Alert")).toBeInTheDocument();
    expect(screen.getByText("Brand")).toBeInTheDocument();
  });

  it("ToastHost renders subtitle, primary Undo action, and secondary View Order action", async () => {
    const onViewOrder = vi.fn();
    const onUndo = vi.fn().mockResolvedValue(undefined);
    render(<ToastHost />);

    toast.success("Moved #PRJ-09 to Execution", {
      subtitle: 'Heard: "Verma order execution me daal do"',
      secondaryActionLabel: "View Order",
      onSecondaryAction: onViewOrder,
      actionLabel: "Undo",
      onAction: onUndo,
    });

    expect(
      await screen.findByText('Heard: "Verma order execution me daal do"')
    ).toBeInTheDocument();
    expect(screen.getByText("Moved #PRJ-09 to Execution")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "View Order" }));
    await waitFor(() => expect(onViewOrder).toHaveBeenCalledTimes(1));

    toast.success("Done", { actionLabel: "Undo", onAction: onUndo });
    fireEvent.click(await screen.findByRole("button", { name: "Undo" }));
    await waitFor(() => expect(onUndo).toHaveBeenCalledTimes(1));
  });

  it("requires 2-step confirmation before archiving a roster member", async () => {
    mockApiFetch.mockResolvedValue({ ok: true });
    const onSaved = vi.fn();
    render(
      <RosterDrawer
        open
        onClose={vi.fn()}
        onSaved={onSaved}
        people={[
          {
            id: "p1",
            full_name: "Ramesh Mistri",
            person_type: "salaried_karigar",
            role_tags: ["mistri"],
          },
        ]}
      />
    );

    fireEvent.click(screen.getByRole("button", { name: "Archive Ramesh Mistri" }));
    expect(mockApiFetch).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: /^Cancel$/i }));
    expect(mockApiFetch).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Archive Ramesh Mistri" }));
    fireEvent.click(screen.getByRole("button", { name: /^Confirm$/i }));
    await waitFor(() => {
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/api/munim/people/p1",
        expect.objectContaining({ method: "PATCH" })
      );
    });
  });

  it("requires 2-step confirmation before marking an order lost", () => {
    const handlePipelineChange = vi.fn();
    render(
      <OrderPipelineHeader
        order={{
          id: "ord-1",
          project_code: "PRJ-101",
          customer_name: "Verma Ji",
          pipeline_stage: "execution",
          payment_stage: "advance_in",
          quoted_total: 100000,
          paid_cache_inr: 40000,
        }}
        orderPricing={{ effectiveTotal: 100000, totalSource: "quoted", hasMismatch: false }}
        lookups={{}}
        pipelineStages={[{ code: "execution", label: "Execution" }]}
        materialStages={[]}
        operators={[]}
        allAssignees={[]}
        attachmentPaths={[]}
        showOrderControls={false}
        setShowOrderControls={vi.fn()}
        editingOrder={null}
        setEditingOrder={vi.fn()}
        startEditOrderDetails={vi.fn()}
        handleSaveOrderDetails={vi.fn()}
        handleSyncDealValueToItemsSum={vi.fn()}
        timeline={null}
        toggleTimeline={vi.fn()}
        busyKey={null}
        uploadErr=""
        orderAttachRef={{ current: null }}
        handleOrderAttachmentFile={vi.fn()}
        handleOpenAttachment={vi.fn()}
        handlePipelineChange={handlePipelineChange}
        handleMaterialTrackChange={vi.fn()}
        handleToggleScopeChanged={vi.fn()}
        activeTab="items"
        setActiveTab={vi.fn()}
        itemsCount={1}
        allMaterialsCount={0}
        toOrderTotal={0}
        onClose={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole("button", { name: /Mark Lost/i }));
    expect(handlePipelineChange).not.toHaveBeenCalled();
    expect(screen.getByText(/Mark order lost\?/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Confirm Lost/i }));
    expect(handlePipelineChange).toHaveBeenCalledWith("lost");
  });
});
