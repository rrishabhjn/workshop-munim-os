import { render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";
import BrandMark from "../components/BrandMark";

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

describe("The Furniture Company Branding", () => {
  beforeEach(() => {
    mockApiFetch.mockReset();
    fakeSupabase.auth.getSession.mockReset();
  });

  it("renders BrandMark variants with sharp 90-degree corners and proper alt text", () => {
    const { rerender } = render(<BrandMark variant="header" />);
    const headerImgs = screen.getAllByAltText("The Furniture Company");
    expect(headerImgs).toHaveLength(2);
    headerImgs.forEach((img) => {
      expect(img.className).toContain("rounded-none");
    });

    rerender(<BrandMark variant="v10c-ivory" className="w-44" />);
    const ivoryLogo = screen.getByAltText("The Furniture Company");
    expect(ivoryLogo.className).toContain("rounded-none");
    expect(ivoryLogo.className).toContain("w-44");
  });

  it("renders TFC V10-C logo and Workshop OS copy on the login screen", async () => {
    fakeSupabase.auth.getSession.mockResolvedValue({ data: { session: null } });

    render(<App />);

    await waitFor(() => {
      expect(screen.getByText(/Sign in with Google/i)).toBeInTheDocument();
    });

    const logo = screen.getByAltText("The Furniture Company");
    expect(logo).toBeInTheDocument();
    expect(logo.className).toContain("rounded-none");
    expect(screen.getByText("Workshop OS")).toBeInTheDocument();
    expect(
      screen.getByText(/Workshop Operations & Management Ledger/i)
    ).toBeInTheDocument();
  });

  it("renders TFC header brand mark alongside portal switchers when signed in", async () => {
    fakeSupabase.auth.getSession.mockResolvedValue({
      data: { session: { user: { id: "u-1" } } },
    });
    mockApiFetch.mockImplementation(async (path) => {
      if (path === "/api/me") {
        return {
          identifier: "shreyansh",
          display_name: "Shreyansh",
          can_login_prod: true,
          can_login_munim: true,
          can_login_attendance: true,
          auth_type: "supabase",
        };
      }
      if (path === "/api/production/overview") {
        return {
          me: {
            person_id: "p-1",
            display_name: "Shreyansh",
            can_login_munim: true,
            auth_type: "supabase",
          },
          people: [],
          orders: [],
          whos_doing_what: [],
          needs_info: [],
          lookups: {},
        };
      }
      return {};
    });

    render(<App />);

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Production/i })).toBeInTheDocument();
    });

    const headerLogos = screen.getAllByAltText("The Furniture Company");
    expect(headerLogos.length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole("button", { name: /Inventory/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Attendance/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Munim/i })).toBeInTheDocument();
  });
});
