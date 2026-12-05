import { act, render, screen } from "@testing-library/react";
import { vi } from "vitest";
import FurnitureLoader, {
  CYCLE_INTERVAL_MS,
  FURNITURE_PIECES,
} from "../components/FurnitureLoader";
import InventoryPortal from "../components/InventoryPortal";
import MunimLedgerTab from "../components/munim/MunimLedgerTab";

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

describe("FurnitureLoader", () => {
  beforeEach(() => {
    mockApiFetch.mockReset();
    fakeSupabase.auth.getSession.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("cycles through sofa, bed, table, armchair, and wardrobe on the 650ms cadence", () => {
    vi.useFakeTimers();
    render(<FurnitureLoader variant="inline" label="Loading Workshop Inventory" />);

    const stage = screen.getByTestId("furniture-loader-stage");
    expect(stage).toHaveAttribute("data-active-piece", "sofa");
    expect(FURNITURE_PIECES.map((p) => p.id)).toEqual([
      "sofa",
      "bed",
      "table",
      "armchair",
      "wardrobe",
    ]);

    const expectedOrder = ["bed", "table", "armchair", "wardrobe", "sofa"];
    for (const nextId of expectedOrder) {
      act(() => {
        vi.advanceTimersByTime(CYCLE_INTERVAL_MS);
      });
      expect(stage).toHaveAttribute("data-active-piece", nextId);
    }
  });

  it("renders splash variant with BrandMark, status role, 5 currentColor SVGs, and no ellipsis", () => {
    render(<FurnitureLoader variant="splash" label="Loading Workshop OS" />);

    const status = screen.getByRole("status");
    expect(status).toHaveTextContent("Loading Workshop OS");
    expect(status.textContent).not.toContain("...");

    const logo = screen.getByAltText("The Furniture Company");
    expect(logo).toBeInTheDocument();
    expect(logo.className).toContain("rounded-none");

    const stage = screen.getByTestId("furniture-loader-stage");
    const svgs = stage.querySelectorAll("svg");
    expect(svgs).toHaveLength(5);
    svgs.forEach((svg) => {
      expect(svg).toHaveAttribute("stroke", "currentColor");
    });
  });

  it("renders FurnitureLoader on App startup splash screen before auth resolves", async () => {
    fakeSupabase.auth.getSession.mockReturnValue(new Promise(() => {}));

    render(<App />);

    expect(screen.getByRole("status")).toBeInTheDocument();
    expect(screen.getByText("Loading Workshop OS")).toBeInTheDocument();
    expect(screen.queryByText(/\.\.\./)).not.toBeInTheDocument();
    expect(screen.getByAltText("The Furniture Company")).toBeInTheDocument();
    expect(screen.getByTestId("furniture-loader-stage")).toHaveAttribute(
      "data-active-piece",
      "sofa"
    );

    // Flush initSupabaseClient() microtask while keeping getSession unresolved
    await act(async () => {
      await Promise.resolve();
    });
    expect(screen.getByText("Loading Workshop OS")).toBeInTheDocument();
  });

  it("renders FurnitureLoader in InventoryPortal when inventoryData is null", () => {
    render(
      <InventoryPortal
        inventoryData={null}
        canMunim={true}
        onRefresh={vi.fn()}
        onOpenOrder={vi.fn()}
      />
    );

    expect(screen.getByRole("status")).toBeInTheDocument();
    expect(screen.getByText("Loading Workshop Inventory")).toBeInTheDocument();
    expect(screen.queryByText(/\.\.\./)).not.toBeInTheDocument();
    expect(screen.getByTestId("furniture-loader-stage")).toHaveAttribute(
      "data-active-piece",
      "sofa"
    );
  });

  it("renders FurnitureLoader in MunimLedgerTab while loading empty passbook rows", () => {
    render(
      <MunimLedgerTab
        ledgerSearch=""
        setLedgerSearch={vi.fn()}
        activeSearch=""
        onSubmitSearch={vi.fn((e) => e.preventDefault())}
        onClearSearch={vi.fn()}
        ledgerAccount=""
        onSelectAccount={vi.fn()}
        accounts={[]}
        ledgerLoading={true}
        onRefresh={vi.fn()}
        ledgerType=""
        onSelectType={vi.fn()}
        ledgerPreset="current_fy"
        onSelectPreset={vi.fn()}
        ledgerDateFrom="2026-04-01"
        ledgerDateTo="2027-03-31"
        ledgerRows={[]}
        ledgerMeta={{ total_matched: 0, truncated: false, total_in_inr: 0, total_out_inr: 0 }}
        ledgerPending={[]}
        ledgerError=""
        onOpenNeedsInfo={vi.fn()}
      />
    );

    expect(screen.getByRole("status")).toBeInTheDocument();
    expect(screen.getByText("Loading Zoho passbook entries")).toBeInTheDocument();
    expect(screen.queryByText(/\.\.\./)).not.toBeInTheDocument();
    expect(screen.getByTestId("furniture-loader-stage")).toHaveAttribute(
      "data-active-piece",
      "sofa"
    );
  });
});
