import { useEffect, useRef, useState } from "react";
import {
  Bell,
  ClipboardList,
  FolderKanban,
  LogOut,
  Users,
} from "lucide-react";
import {
  apiFetch,
  getSupabaseClient,
  getTelegramInitData,
  initSupabaseClient,
  parseErrorMessage,
} from "./lib/api";
import { toast } from "./lib/toast";
import WhosDoingWhat from "./components/WhosDoingWhat";
import AllOrdersBoard from "./components/AllOrdersBoard";
import RosterDrawer from "./components/RosterDrawer";
import MunimPortal from "./components/MunimPortal";
import InventoryPortal from "./components/InventoryPortal";
import AttendancePortal from "./components/AttendancePortal";
import AgentCommandBar from "./components/AgentCommandBar";
import ToastHost from "./components/ToastHost";
import TopProgressBar from "./components/TopProgressBar";
import BrandMark from "./components/BrandMark";

function detectInitialDomain() {
  if (typeof window !== "undefined") {
    if (window.location.pathname.startsWith("/munim")) return "munim";
    if (window.location.pathname.startsWith("/inventory")) return "inventory";
    if (window.location.pathname.startsWith("/attendance")) return "attendance";
  }
  return "production";
}

export default function App() {
  const [authChecked, setAuthChecked] = useState(false);
  const [sbClient, setSbClient] = useState(() => getSupabaseClient());
  const [domain, setDomain] = useState(detectInitialDomain);
  const [prodTab, setProdTab] = useState("whos_doing_what");
  const [meProfile, setMeProfile] = useState(null);
  const [prodData, setProdData] = useState(null);
  const [munimData, setMunimData] = useState(null);
  const [inventoryData, setInventoryData] = useState(null);
  const [selectedOrderId, setSelectedOrderId] = useState(null);
  const [showRoster, setShowRoster] = useState(false);
  const [showNeedsInfo, setShowNeedsInfo] = useState(false);
  const [busyQueueKey, setBusyQueueKey] = useState(null);
  const [error, setError] = useState("");
  const loadedUserIdRef = useRef(null);
  const initialLoadInFlightRef = useRef(false);
  const prodDataRef = useRef(null);
  const prodRefreshSeqRef = useRef(0);
  const staleDomainsRef = useRef({
    production: false,
    inventory: false,
    munim: false,
  });

  function applyProdData(nextOrUpdater) {
    const next =
      typeof nextOrUpdater === "function"
        ? nextOrUpdater(prodDataRef.current)
        : nextOrUpdater;
    prodDataRef.current = next;
    setProdData(next);
  }

  async function loadAllData({ force = false, userId = null } = {}) {
    if (!force && initialLoadInFlightRef.current) return;
    if (!force && userId && loadedUserIdRef.current === userId) return;
    initialLoadInFlightRef.current = true;
    try {
      setError("");
      const me = await apiFetch("/api/me");
      loadedUserIdRef.current = userId || me?.identifier || "loaded";
      setMeProfile(me);
      const canMunim = me?.can_login_munim === true;
      const canProd = me?.can_login_prod !== false || canMunim;
      const canAtt = me?.can_login_attendance === true || canMunim;

      if (!canProd && !canMunim && canAtt) {
        prodRefreshSeqRef.current += 1;
        applyProdData(null);
        setInventoryData(null);
        setMunimData(null);
        setDomain("attendance");
        if (
          typeof window !== "undefined" &&
          !window.location.pathname.startsWith("/attendance")
        ) {
          window.history.replaceState(
            {},
            "",
            `/attendance${window.location.search || ""}`
          );
        }
        return;
      }

      if (!canProd && !canMunim) {
        prodRefreshSeqRef.current += 1;
        applyProdData(null);
        setInventoryData(null);
        setMunimData(null);
        return;
      }

      const seq = ++prodRefreshSeqRef.current;
      const pOverview = await apiFetch("/api/production/overview");
      if (seq === prodRefreshSeqRef.current) {
        applyProdData(pOverview);
        staleDomainsRef.current = {
          production: false,
          inventory: false,
          munim: false,
        };
      }
      apiFetch("/api/inventory/overview")
        .then(setInventoryData)
        .catch(() => setInventoryData(null));

      if (canMunim) {
        apiFetch("/api/munim/overview")
          .then(setMunimData)
          .catch(() => setMunimData(null));
      } else {
        setMunimData(null);
        setDomain((cur) => {
          if (cur === "munim") return "production";
          if (cur === "attendance" && !canAtt) return "production";
          return cur;
        });
        if (window.location.pathname.startsWith("/munim")) {
          window.history.replaceState({}, "", "/production");
        }
      }
      if (!canAtt && window.location.pathname.startsWith("/attendance")) {
        setDomain("production");
        window.history.replaceState({}, "", "/production");
      }
    } catch (err) {
      loadedUserIdRef.current = null;
      prodRefreshSeqRef.current += 1;
      setMeProfile(null);
      applyProdData(null);
      setInventoryData(null);
      setMunimData(null);
      setError(err.message || "Authentication required");
    } finally {
      initialLoadInFlightRef.current = false;
      setAuthChecked(true);
    }
  }

  async function refreshActiveDomain(
    targetDomain = domain,
    { markOthersStale = true, refreshInventory = false } = {}
  ) {
    if (targetDomain === "attendance") return;
    const canMunim =
      meProfile?.can_login_munim === true ||
      prodDataRef.current?.me?.can_login_munim === true;
    if (targetDomain === "inventory") {
      const invOverview = await apiFetch("/api/inventory/overview");
      setInventoryData(invOverview);
      staleDomainsRef.current.inventory = false;
      if (markOthersStale) {
        staleDomainsRef.current.production = true;
        staleDomainsRef.current.munim = true;
      }
    } else if (targetDomain === "munim" && canMunim) {
      const mOverview = await apiFetch("/api/munim/overview");
      setMunimData(mOverview);
      staleDomainsRef.current.munim = false;
      if (markOthersStale) {
        staleDomainsRef.current.production = true;
        staleDomainsRef.current.inventory = true;
      }
    } else {
      const seq = ++prodRefreshSeqRef.current;
      if (refreshInventory) {
        const [pOverview, invOverview] = await Promise.all([
          apiFetch("/api/production/overview"),
          apiFetch("/api/inventory/overview"),
        ]);
        setInventoryData(invOverview);
        staleDomainsRef.current.inventory = false;
        if (seq === prodRefreshSeqRef.current) {
          applyProdData(pOverview);
          staleDomainsRef.current.production = false;
        }
        if (markOthersStale) {
          staleDomainsRef.current.munim = true;
        }
      } else {
        const pOverview = await apiFetch("/api/production/overview");
        if (seq === prodRefreshSeqRef.current) {
          applyProdData(pOverview);
          staleDomainsRef.current.production = false;
        }
        if (markOthersStale) {
          staleDomainsRef.current.inventory = true;
          staleDomainsRef.current.munim = true;
        }
      }
    }
  }

  useEffect(() => {
    const tg = window.Telegram?.WebApp;
    if (tg) {
      tg.ready();
      tg.expand();
      try {
        tg.setHeaderColor?.("#4F171A");
        tg.setBackgroundColor?.("#F6F1EA");
      } catch {
        // Ignore on older Telegram WebApp clients without theme setters
      }
    }

    if (getTelegramInitData()) {
      loadAllData({ userId: "telegram" });
      return;
    }

    let authSub = null;
    let cancelled = false;

    initSupabaseClient().then((sb) => {
      if (cancelled) return;
      setSbClient(sb);
      if (!sb) {
        setAuthChecked(true);
        return;
      }
      sb.auth.getSession().then(({ data }) => {
        if (cancelled) return;
        const sess = data?.session;
        if (sess) {
          const uid = sess.user?.id || sess.user?.email || "supabase";
          loadAllData({ userId: uid });
        } else {
          setAuthChecked(true);
        }
      });
      const { data: sub } = sb.auth.onAuthStateChange((ev, session) => {
        if (!session) {
          loadedUserIdRef.current = null;
          prodRefreshSeqRef.current += 1;
          setMeProfile(null);
          applyProdData(null);
          setInventoryData(null);
          setMunimData(null);
          setAuthChecked(true);
          return;
        }
        if (ev === "TOKEN_REFRESHED") return;
        const uid = session.user?.id || session.user?.email || "supabase";
        if (loadedUserIdRef.current === uid) return;
        loadAllData({ userId: uid });
      });
      authSub = sub?.subscription || null;
    });

    return () => {
      cancelled = true;
      if (authSub) authSub.unsubscribe();
    };
  }, []);

  function switchDomain(nextDomain) {
    const canMunim = meProfile?.can_login_munim === true;
    const canProd = meProfile?.can_login_prod !== false || canMunim;
    const canAtt = meProfile?.can_login_attendance === true || canMunim;
    if (!canProd && !canMunim && canAtt) {
      nextDomain = "attendance";
    } else if (nextDomain === "munim" && !canMunim) {
      nextDomain = "production";
    } else if (nextDomain === "attendance" && !canAtt) {
      nextDomain = "production";
    }
    setDomain(nextDomain);
    if (nextDomain !== "attendance") {
      const needsLoad =
        staleDomainsRef.current[nextDomain] ||
        (nextDomain === "inventory" && !inventoryData) ||
        (nextDomain === "munim" && canMunim && !munimData);
      if (needsLoad) {
        refreshActiveDomain(nextDomain, { markOthersStale: false }).catch(() => {});
      }
    }
    const targetPath =
      nextDomain === "munim"
        ? "/munim"
        : nextDomain === "inventory"
        ? "/inventory"
        : nextDomain === "attendance"
        ? "/attendance"
        : "/production";
    if (window.location.pathname !== targetPath) {
      window.history.pushState({}, "", targetPath);
    }
  }

  async function handleGoogleLogin() {
    if (!sbClient) return;
    await sbClient.auth.signInWithOAuth({
      provider: "google",
      options: { redirectTo: `${window.location.origin}${window.location.pathname}` },
    });
  }

  async function handleLogout() {
    loadedUserIdRef.current = null;
    prodRefreshSeqRef.current += 1;
    if (sbClient) await sbClient.auth.signOut();
    setMeProfile(null);
    applyProdData(null);
    setInventoryData(null);
    setMunimData(null);
  }

  function showUndoBanner(message, eventIds) {
    toast.success(message || "Updated", {
      duration: 6000,
      actionLabel: eventIds?.length ? "Undo" : null,
      onAction: eventIds?.length ? () => handleUndoEvents(eventIds) : null,
    });
  }

  function patchOrderOptimistically(orderId, updaterFn) {
    prodRefreshSeqRef.current += 1;
    const prevOrder =
      prodDataRef.current?.orders?.find((o) => o.id === orderId) || null;
    applyProdData((prev) => {
      if (!prev?.orders) return prev;
      return {
        ...prev,
        orders: prev.orders.map((o) => (o.id === orderId ? updaterFn(o) : o)),
      };
    });
    return () => {
      if (!prevOrder) return;
      prodRefreshSeqRef.current += 1;
      applyProdData((prev) =>
        prev?.orders
          ? {
              ...prev,
              orders: prev.orders.map((o) => (o.id === orderId ? prevOrder : o)),
            }
          : prev
      );
    };
  }

  async function handleUndoEvents(eventIds) {
    try {
      await apiFetch("/api/production/undo", {
        method: "POST",
        body: JSON.stringify({ event_ids: eventIds }),
      });
      toast.success("Action undone");
      await refreshActiveDomain("production");
    } catch (err) {
      toast.error(parseErrorMessage(err, "Could not undo action."));
    }
  }

  async function handleQuickAdvanceFromQueue(workRow, nextCode) {
    const rowKey = `${workRow.work_kind}-${workRow.project_id}-${workRow.item_id || "p"}`;
    const prevSnapshot = prodDataRef.current;
    prodRefreshSeqRef.current += 1;
    const isTerminal =
      nextCode === "qc_done" ||
      nextCode === "all_in_shop" ||
      nextCode === "delivered" ||
      nextCode === "execution";
    const stageLookupList =
      workRow.work_kind === "project_pipeline"
        ? prodDataRef.current?.lookups?.pipeline_stages
        : workRow.work_kind === "material_track"
        ? prodDataRef.current?.lookups?.material_stages
        : prodDataRef.current?.lookups?.item_stages;
    const nextLabel =
      (stageLookupList || []).find((s) => s.code === nextCode)?.label || nextCode;

    setBusyQueueKey(rowKey);
    applyProdData((prev) => {
      if (!prev?.whos_doing_what) return prev;
      const nextRows = prev.whos_doing_what
        .filter((w) => {
          const k = `${w.work_kind}-${w.project_id}-${w.item_id || "p"}`;
          return !(isTerminal && k === rowKey);
        })
        .map((w) => {
          const k = `${w.work_kind}-${w.project_id}-${w.item_id || "p"}`;
          return k === rowKey
            ? { ...w, stage_code: nextCode, stage_label: nextLabel, days_in_stage: 0 }
            : w;
        });
      return { ...prev, whos_doing_what: nextRows };
    });

    try {
      let res = null;
      if (workRow.work_kind === "project_pipeline") {
        res = await apiFetch(
          `/api/production/orders/${workRow.project_id}/pipeline`,
          {
            method: "POST",
            body: JSON.stringify({ to_stage: nextCode }),
          }
        );
      } else if (workRow.work_kind === "material_track") {
        res = await apiFetch(
          `/api/production/orders/${workRow.project_id}/material`,
          {
            method: "POST",
            body: JSON.stringify({ to_stage: nextCode }),
          }
        );
      } else if (workRow.work_kind === "item_execution" && workRow.item_id) {
        res = await apiFetch(`/api/production/items/${workRow.item_id}`, {
          method: "PATCH",
          body: JSON.stringify({ to_stage: nextCode }),
        });
      }
      if (res?.undo_event_ids?.length) {
        showUndoBanner(res.receipt || `Moved to ${nextLabel}`, res.undo_event_ids);
      } else {
        toast.success(res?.receipt || `Moved to ${nextLabel}`);
      }
      await refreshActiveDomain("production");
    } catch (err) {
      prodRefreshSeqRef.current += 1;
      if (prevSnapshot) applyProdData(prevSnapshot);
      toast.error(parseErrorMessage(err, "Failed advancing stage."));
    } finally {
      setBusyQueueKey(null);
    }
  }

  if (!authChecked) {
    return (
      <>
        <TopProgressBar />
        <ToastHost />
        <div className="min-h-screen bg-tfc-linen flex flex-col items-center justify-center gap-4 p-6 text-stone-600">
          <BrandMark variant="v10c-oxblood" className="w-36" />
          <div className="text-xs font-semibold tracking-wide uppercase text-stone-500">
            Loading Workshop OS...
          </div>
        </div>
      </>
    );
  }

  if (!meProfile) {
    return (
      <>
        <TopProgressBar />
        <ToastHost />
        <div className="min-h-screen flex items-center justify-center p-4 bg-tfc-linen">
          <div className="bg-white max-w-sm w-full rounded-2xl border border-stone-200 overflow-hidden text-center shadow-md">
            <div className="bg-tfc-oxblood px-8 py-9 flex items-center justify-center border-b border-tfc-espresso">
              <BrandMark variant="v10c-ivory" className="w-44" />
            </div>
            <div className="p-6 space-y-4">
              <div className="space-y-1">
                <h1 className="text-xs font-extrabold uppercase tracking-[0.18em] text-tfc-oxblood">
                  Workshop OS
                </h1>
                <p className="text-sm text-stone-600">
                  Workshop Operations &amp; Management Ledger
                </p>
              </div>
              {error && (
                <div className="text-xs bg-rose-50 text-rose-800 border border-rose-200 rounded-xl p-2.5">
                  {error}
                </div>
              )}
              {sbClient ? (
                <button
                  onClick={handleGoogleLogin}
                  className="w-full min-h-[48px] rounded-xl bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen font-semibold shadow-sm transition"
                >
                  Sign in with Google
                </button>
              ) : (
                <p className="text-xs text-stone-500">
                  Open inside Telegram Mini App, or set VITE_SUPABASE_URL &amp;
                  VITE_SUPABASE_PUBLISHABLE_KEY for browser login.
                </p>
              )}
            </div>
          </div>
        </div>
      </>
    );
  }

  const canMunim = meProfile.can_login_munim === true;
  const canProd = meProfile.can_login_prod !== false || canMunim;
  const canAtt = meProfile.can_login_attendance === true || canMunim;
  const isAttendanceOnly = canAtt && !canProd && !canMunim;

  if (!canProd && !canMunim && !canAtt) {
    return (
      <>
        <TopProgressBar />
        <ToastHost />
        <div className="min-h-screen flex items-center justify-center p-4 bg-tfc-linen">
          <div className="bg-white max-w-sm w-full rounded-2xl border border-stone-200 p-6 text-center space-y-4 shadow-sm">
            <BrandMark variant="v10c-oxblood" className="w-32 mx-auto" />
            <h1 className="text-lg font-bold text-stone-900">Portal Access Disabled</h1>
            <p className="text-xs text-stone-600">
              Ask Owner/Munim to enable Production, Attendance, or Munim access for your account.
            </p>
            {meProfile.auth_type === "supabase" && (
              <button
                onClick={handleLogout}
                className="w-full min-h-[44px] rounded-xl border border-stone-300 text-xs font-bold text-stone-700 hover:bg-stone-50"
              >
                Sign Out
              </button>
            )}
          </div>
        </div>
      </>
    );
  }

  if (isAttendanceOnly) {
    return (
      <>
        <TopProgressBar />
        <ToastHost />
        <div className="min-h-screen bg-tfc-linen text-stone-900">
          <header className="sticky top-0 z-30 bg-tfc-oxblood text-tfc-linen border-b border-tfc-espresso shadow-sm">
            <div className="max-w-5xl mx-auto px-3 py-2.5 flex items-center justify-between gap-2">
              <div className="flex items-center gap-3 min-w-0">
                <BrandMark variant="header" />
                <div className="px-3 py-1.5 rounded-xl bg-white/15 border border-white/20 text-tfc-linen text-xs font-bold whitespace-nowrap">
                  📋 Attendance Portal
                </div>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-xs font-semibold text-tfc-linen/90">
                  {meProfile.display_name}
                </span>
                {meProfile.auth_type === "supabase" && (
                  <button
                    onClick={handleLogout}
                    title="Sign out"
                    className="min-h-[40px] min-w-[40px] flex items-center justify-center rounded-xl text-tfc-linen/80 hover:text-tfc-linen hover:bg-white/10"
                  >
                    <LogOut className="w-4 h-4" />
                  </button>
                )}
              </div>
            </div>
          </header>
          <main className="max-w-5xl mx-auto px-3 pt-4">
            <AttendancePortal me={meProfile} />
          </main>
        </div>
      </>
    );
  }

  if (!prodData?.me) {
    return (
      <>
        <TopProgressBar />
        <ToastHost />
        <div className="min-h-screen bg-tfc-linen flex flex-col items-center justify-center gap-4 p-6 text-stone-600">
          <BrandMark variant="v10c-oxblood" className="w-36" />
          <div className="text-xs font-semibold tracking-wide uppercase text-stone-500">
            Loading Workshop Workspace...
          </div>
        </div>
      </>
    );
  }

  const needsInfoList = prodData.needs_info || [];
  const defaultDomain = canProd ? "production" : canMunim ? "munim" : "attendance";

  return (
    <div className="min-h-screen bg-tfc-linen text-stone-900">
      <TopProgressBar />
      <ToastHost />
      {/* Top Header with TFC Brand Bar, Domain Switcher & Needs Info Bell */}
      <header className="sticky top-0 z-30 shadow-sm">
        <div className="bg-tfc-oxblood text-tfc-linen border-b border-tfc-espresso">
          <div className="max-w-6xl mx-auto px-3 py-2.5 flex flex-wrap items-center justify-between gap-2.5">
            <button
              type="button"
              onClick={() => switchDomain(defaultDomain)}
              title="The Furniture Company · Workshop OS"
              className="min-h-[40px] px-1 flex items-center text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-tfc-linen/60"
            >
              <BrandMark variant="header" />
            </button>

            <div className="order-3 lg:order-2 w-full lg:w-auto flex items-center gap-1 bg-tfc-espresso/75 p-1 rounded-xl border border-white/10 flex-wrap">
              <button
                onClick={() => switchDomain("production")}
                className={`min-h-[38px] px-3 rounded-lg text-xs font-bold transition ${
                  domain === "production"
                    ? "bg-tfc-linen text-tfc-oxblood shadow-sm"
                    : "text-tfc-linen/80 hover:text-tfc-linen hover:bg-white/10"
                }`}
              >
                🏭 Production
              </button>
              <button
                onClick={() => switchDomain("inventory")}
                className={`min-h-[38px] px-3 rounded-lg text-xs font-bold transition ${
                  domain === "inventory"
                    ? "bg-tfc-linen text-tfc-oxblood shadow-sm"
                    : "text-tfc-linen/80 hover:text-tfc-linen hover:bg-white/10"
                }`}
              >
                📦 Inventory
              </button>
              {canAtt && (
                <button
                  onClick={() => switchDomain("attendance")}
                  className={`min-h-[38px] px-3 rounded-lg text-xs font-bold transition ${
                    domain === "attendance"
                      ? "bg-tfc-linen text-tfc-oxblood shadow-sm"
                      : "text-tfc-linen/80 hover:text-tfc-linen hover:bg-white/10"
                  }`}
                >
                  📋 Attendance
                </button>
              )}
              {canMunim && (
                <button
                  onClick={() => switchDomain("munim")}
                  className={`min-h-[38px] px-3 rounded-lg text-xs font-bold transition ${
                    domain === "munim"
                      ? "bg-tfc-linen text-tfc-oxblood shadow-sm"
                      : "text-tfc-linen/80 hover:text-tfc-linen hover:bg-white/10"
                  }`}
                >
                  📒 Munim
                </button>
              )}
            </div>

            <div className="order-2 lg:order-3 flex items-center gap-1.5">
              {domain === "production" && (
                <button
                  onClick={() => setShowRoster(true)}
                  className="min-h-[40px] px-3 rounded-xl border border-white/20 bg-white/10 hover:bg-white/15 text-xs font-semibold text-tfc-linen flex items-center gap-1.5 transition"
                >
                  <Users className="w-4 h-4" />
                  <span className="hidden sm:inline">Roster</span>
                </button>
              )}

              <button
                onClick={() => setShowNeedsInfo(true)}
                className={`min-h-[40px] px-3 rounded-xl border text-xs font-bold flex items-center gap-1.5 transition ${
                  needsInfoList.length > 0
                    ? "bg-amber-300 border-amber-200 text-tfc-espresso shadow-sm"
                    : "bg-white/10 border-white/20 text-tfc-linen/90 hover:bg-white/15"
                }`}
              >
                <Bell className="w-4 h-4" />
                <span>Needs Info ({needsInfoList.length})</span>
              </button>

              {prodData.me.auth_type === "supabase" && (
                <button
                  onClick={handleLogout}
                  title="Sign out"
                  className="min-h-[40px] min-w-[40px] flex items-center justify-center rounded-xl text-tfc-linen/80 hover:text-tfc-linen hover:bg-white/10 transition"
                >
                  <LogOut className="w-4 h-4" />
                </button>
              )}
            </div>
          </div>
        </div>

        {/* Production 2-Screen Sub-Nav */}
        {domain === "production" && (
          <div className="bg-white/95 backdrop-blur border-b border-stone-200">
            <div className="max-w-6xl mx-auto px-3 py-2 flex items-center gap-2">
              <button
                onClick={() => setProdTab("whos_doing_what")}
                className={`flex-1 min-h-[42px] rounded-xl text-xs font-bold flex items-center justify-center gap-1.5 transition ${
                  prodTab === "whos_doing_what"
                    ? "bg-tfc-espresso text-tfc-linen shadow-sm"
                    : "bg-tfc-travertine/80 text-stone-700 hover:bg-tfc-travertine"
                }`}
              >
                <ClipboardList className="w-4 h-4" />
                <span>Who&apos;s Doing What</span>
              </button>
              <button
                onClick={() => setProdTab("all_orders")}
                className={`flex-1 min-h-[42px] rounded-xl text-xs font-bold flex items-center justify-center gap-1.5 transition ${
                  prodTab === "all_orders"
                    ? "bg-tfc-espresso text-tfc-linen shadow-sm"
                    : "bg-tfc-travertine/80 text-stone-700 hover:bg-tfc-travertine"
                }`}
              >
                <FolderKanban className="w-4 h-4" />
                <span>All Orders ({(prodData.orders || []).length})</span>
              </button>
            </div>
          </div>
        )}
      </header>

      {/* Main Content */}
      <main className="max-w-6xl mx-auto px-3 pt-4">
        {domain === "attendance" && canAtt ? (
          <AttendancePortal me={meProfile} />
        ) : domain === "inventory" ? (
          <InventoryPortal
            inventoryData={inventoryData}
            canMunim={canMunim}
            onRefresh={() => refreshActiveDomain("inventory")}
            onOpenOrder={(projectId) => {
              switchDomain("production");
              setProdTab("all_orders");
              setSelectedOrderId(projectId);
            }}
          />
        ) : domain === "production" || !canMunim ? (
          prodTab === "whos_doing_what" ? (
            <WhosDoingWhat
              me={prodData.me}
              people={prodData.people}
              whosDoingWhat={prodData.whos_doing_what}
              busyWorkKey={busyQueueKey}
              onQuickAdvance={handleQuickAdvanceFromQueue}
              onOpenOrder={(projectId) => {
                setSelectedOrderId(projectId);
                setProdTab("all_orders");
              }}
            />
          ) : (
            <AllOrdersBoard
              lookups={prodData.lookups}
              people={prodData.people}
              orders={prodData.orders}
              inventoryItems={inventoryData?.items || []}
              selectedOrderId={selectedOrderId}
              onSelectOrder={setSelectedOrderId}
              onMutated={(opts) =>
                refreshActiveDomain("production", {
                  refreshInventory: Boolean(opts?.refreshInventory),
                })
              }
              onOptimisticPatchOrder={patchOrderOptimistically}
              onShowUndoToast={showUndoBanner}
            />
          )
        ) : (
          <MunimPortal
            munimData={munimData}
            onRefresh={() => refreshActiveDomain("munim")}
            onOpenNeedsInfo={() => setShowNeedsInfo(true)}
          />
        )}
      </main>

      {/* Roster Slide-Over */}
      <RosterDrawer
        open={showRoster}
        onClose={() => setShowRoster(false)}
        people={prodData.people}
        onSaved={() => refreshActiveDomain("production")}
      />

      {/* Persistent Omnichannel AI Command Bar + Needs Info Drawer */}
      {domain !== "attendance" && (
        <AgentCommandBar
          domainScope={domain}
          viewingProjectId={
            domain === "production" && prodTab === "all_orders"
              ? selectedOrderId
              : null
          }
          paymentAccounts={
            munimData?.payment_accounts || inventoryData?.payment_accounts || []
          }
          needsInfo={needsInfoList}
          showNeedsInfo={showNeedsInfo}
          onCloseNeedsInfo={() => setShowNeedsInfo(false)}
          onNeedsInfoUpdated={(fresh) =>
            applyProdData((prev) => (prev ? { ...prev, needs_info: fresh } : prev))
          }
          undoToast={null}
          onDismissUndoToast={() => {}}
          onTriggerUndoEvents={handleUndoEvents}
          onAfterAgentMutation={() => refreshActiveDomain(domain)}
          onViewOrder={(projectId) => {
            switchDomain("production");
            setProdTab("all_orders");
            setSelectedOrderId(projectId);
          }}
        />
      )}
    </div>
  );
}
