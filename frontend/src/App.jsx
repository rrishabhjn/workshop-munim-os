import { Suspense, lazy, useEffect, useRef, useState } from "react";
import {
  Bell,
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
import AllOrdersBoard from "./components/AllOrdersBoard";
import ToastHost from "./components/ToastHost";
import TopProgressBar from "./components/TopProgressBar";
import BrandMark from "./components/BrandMark";
import FurnitureLoader from "./components/FurnitureLoader";

const RosterDrawer = lazy(() => import("./components/RosterDrawer"));
const MunimPortal = lazy(() => import("./components/MunimPortal"));
const InventoryPortal = lazy(() => import("./components/InventoryPortal"));
const AttendancePortal = lazy(() => import("./components/AttendancePortal"));
const AgentCommandBar = lazy(() => import("./components/AgentCommandBar"));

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
  const [meProfile, setMeProfile] = useState(null);
  const [prodData, setProdData] = useState(null);
  const [munimData, setMunimData] = useState(null);
  const [inventoryData, setInventoryData] = useState(null);
  const [needsInfoList, setNeedsInfoList] = useState([]);
  const [needsInfoLoaded, setNeedsInfoLoaded] = useState(false);
  const [selectedOrderId, setSelectedOrderId] = useState(null);
  const [showRoster, setShowRoster] = useState(false);
  const [showNeedsInfo, setShowNeedsInfo] = useState(false);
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
        setNeedsInfoList([]);
        setNeedsInfoLoaded(false);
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
        setNeedsInfoList([]);
        setNeedsInfoLoaded(false);
        return;
      }

      let effectiveDomain = detectInitialDomain();
      if (effectiveDomain === "munim" && !canMunim) {
        effectiveDomain = "production";
        if (typeof window !== "undefined" && window.location.pathname.startsWith("/munim")) {
          window.history.replaceState({}, "", "/production");
        }
      } else if (effectiveDomain === "attendance" && !canAtt) {
        effectiveDomain = "production";
        if (typeof window !== "undefined" && window.location.pathname.startsWith("/attendance")) {
          window.history.replaceState({}, "", "/production");
        }
      }
      setDomain(effectiveDomain);

      if (effectiveDomain === "attendance") {
        return;
      }
      if (effectiveDomain === "inventory") {
        const invOverview = await apiFetch("/api/inventory/overview");
        setInventoryData(invOverview);
        staleDomainsRef.current.inventory = false;
        return;
      }
      if (effectiveDomain === "munim") {
        const mOverview = await apiFetch("/api/munim/overview");
        setMunimData(mOverview);
        setNeedsInfoList(mOverview?.needs_info || []);
        setNeedsInfoLoaded(true);
        staleDomainsRef.current.munim = false;
        return;
      }

      const seq = ++prodRefreshSeqRef.current;
      const pOverview = await apiFetch("/api/production/overview");
      if (seq === prodRefreshSeqRef.current) {
        applyProdData(pOverview);
        setNeedsInfoList(pOverview?.needs_info || []);
        setNeedsInfoLoaded(true);
        staleDomainsRef.current.production = false;
      }
    } catch (err) {
      loadedUserIdRef.current = null;
      prodRefreshSeqRef.current += 1;
      setMeProfile(null);
      applyProdData(null);
      setInventoryData(null);
      setMunimData(null);
      setNeedsInfoList([]);
      setNeedsInfoLoaded(false);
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
      setNeedsInfoList(mOverview?.needs_info || []);
      setNeedsInfoLoaded(true);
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
          setNeedsInfoList(pOverview?.needs_info || []);
          setNeedsInfoLoaded(true);
          staleDomainsRef.current.production = false;
        }
        if (markOthersStale) {
          staleDomainsRef.current.munim = true;
        }
      } else {
        const pOverview = await apiFetch("/api/production/overview");
        if (seq === prodRefreshSeqRef.current) {
          applyProdData(pOverview);
          setNeedsInfoList(pOverview?.needs_info || []);
          setNeedsInfoLoaded(true);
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

  useEffect(() => {
    const handleUnauth = (ev) => {
      const msg = ev?.detail?.message;
      loadedUserIdRef.current = null;
      prodRefreshSeqRef.current += 1;
      setMeProfile(null);
      applyProdData(null);
      setInventoryData(null);
      setMunimData(null);
      setNeedsInfoList([]);
      setNeedsInfoLoaded(false);
      setError(typeof msg === "string" && msg ? msg : "Session expired — please sign in again.");
      sbClient?.auth?.signOut?.().catch(() => {});
    };
    window.addEventListener("tfc:unauthorized", handleUnauth);
    return () => window.removeEventListener("tfc:unauthorized", handleUnauth);
  }, [sbClient]);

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
        (nextDomain === "production" && !prodDataRef.current) ||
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

  if (!authChecked) {
    return (
      <>
        <TopProgressBar />
        <ToastHost />
        <FurnitureLoader variant="splash" label="Loading Workshop OS" />
      </>
    );
  }

  if (!meProfile) {
    return (
      <>
        <TopProgressBar />
        <ToastHost />
        <div className="min-h-screen flex items-center justify-center p-4 bg-tfc-linen">
          <div className="bg-white max-w-sm w-full rounded-xl border border-stone-200 overflow-hidden text-center shadow-md">
            <div className="bg-tfc-oxblood px-8 py-9 flex items-center justify-center border-b border-tfc-espresso">
              <BrandMark variant="v10c-ivory" className="w-44" />
            </div>
            <div className="p-6 space-y-4">
              <div className="space-y-1">
                <h1 className="text-xs font-bold uppercase tracking-[0.18em] text-tfc-oxblood">
                  Workshop OS
                </h1>
                <p className="text-sm text-stone-600">
                  Workshop Operations &amp; Management Ledger
                </p>
              </div>
              {error && (
                <div className="text-xs bg-rose-50 text-rose-800 border border-rose-200 rounded-lg p-2.5">
                  {error}
                </div>
              )}
              {sbClient ? (
                <button
                  onClick={handleGoogleLogin}
                  className="w-full min-h-[48px] rounded-lg bg-tfc-oxblood hover:bg-tfc-espresso text-tfc-linen font-semibold shadow-sm transition"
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
          <div className="bg-white max-w-sm w-full rounded-xl border border-stone-200 p-6 text-center space-y-4 shadow-sm">
            <BrandMark variant="v10c-oxblood" className="w-32 mx-auto" />
            <h1 className="text-lg font-bold text-stone-900">Portal Access Disabled</h1>
            <p className="text-xs text-stone-600">
              Ask Owner/Munim to enable Production, Attendance, or Munim access for your account.
            </p>
            {meProfile.auth_type === "supabase" && (
              <button
                onClick={handleLogout}
                className="w-full min-h-[44px] rounded-lg border border-stone-300 text-xs font-bold text-stone-700 hover:bg-stone-50"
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
                <div className="px-3 py-1.5 rounded-lg bg-white/15 border border-white/20 text-tfc-linen text-xs font-bold whitespace-nowrap">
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
                    className="min-h-[40px] min-w-[40px] flex items-center justify-center rounded-lg text-tfc-linen/80 hover:text-tfc-linen hover:bg-white/10"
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

  const defaultDomain = canProd ? "production" : canMunim ? "munim" : "attendance";

  function openNeedsInfoDrawer() {
    setShowNeedsInfo(true);
    if (!needsInfoLoaded) {
      apiFetch("/api/agent/needs-info")
        .then((rows) => {
          if (Array.isArray(rows)) setNeedsInfoList(rows);
          setNeedsInfoLoaded(true);
        })
        .catch(() => {});
    }
  }

  return (
    <div className="min-h-screen bg-tfc-linen text-stone-900">
      <TopProgressBar />
      <ToastHost />
      {/* Top Header with TFC Brand Bar, Domain Switcher & Needs Info Bell */}
      <header className="sticky top-0 z-30 shadow-sm">
        <div className="bg-tfc-oxblood text-tfc-linen border-b border-tfc-espresso">
          <div className="max-w-6xl mx-auto px-3 py-2 sm:py-2.5 flex flex-wrap items-center justify-between gap-2">
            <button
              type="button"
              onClick={() => switchDomain(defaultDomain)}
              title="The Furniture Company · Workshop OS"
              className="min-h-[40px] px-1 flex items-center text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-tfc-linen/60 shrink-0"
            >
              <BrandMark variant="header" />
            </button>

            <div className="order-3 lg:order-2 w-full lg:w-auto flex flex-nowrap items-center gap-1 bg-tfc-espresso/75 p-1 rounded-lg border border-white/10 overflow-x-auto no-scrollbar">
              <button
                onClick={() => switchDomain("production")}
                className={`min-h-[38px] px-3 rounded-md text-xs font-bold whitespace-nowrap shrink-0 transition ${
                  domain === "production"
                    ? "bg-tfc-linen text-tfc-oxblood shadow-sm"
                    : "text-tfc-linen/80 hover:text-tfc-linen hover:bg-white/10"
                }`}
              >
                🏭 Production
              </button>
              <button
                onClick={() => switchDomain("inventory")}
                className={`min-h-[38px] px-3 rounded-md text-xs font-bold whitespace-nowrap shrink-0 transition ${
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
                  className={`min-h-[38px] px-3 rounded-md text-xs font-bold whitespace-nowrap shrink-0 transition ${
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
                  className={`min-h-[38px] px-3 rounded-md text-xs font-bold whitespace-nowrap shrink-0 transition ${
                    domain === "munim"
                      ? "bg-tfc-linen text-tfc-oxblood shadow-sm"
                      : "text-tfc-linen/80 hover:text-tfc-linen hover:bg-white/10"
                  }`}
                >
                  📒 Munim
                </button>
              )}
            </div>

            <div className="order-2 lg:order-3 flex items-center gap-1.5 shrink-0">
              {domain === "production" && (
                <button
                  onClick={() => setShowRoster(true)}
                  className="min-h-[40px] px-3 rounded-lg border border-white/20 bg-white/10 hover:bg-white/15 text-xs font-semibold text-tfc-linen flex items-center gap-1.5 transition"
                >
                  <Users className="w-4 h-4" />
                  <span className="hidden sm:inline">Roster</span>
                </button>
              )}

              <button
                onClick={openNeedsInfoDrawer}
                className={`min-h-[40px] px-2.5 sm:px-3 rounded-lg border text-xs font-bold flex items-center gap-1.5 transition ${
                  needsInfoList.length > 0
                    ? "bg-amber-300 border-amber-200 text-tfc-espresso shadow-sm"
                    : "bg-white/10 border-white/20 text-tfc-linen/90 hover:bg-white/15"
                }`}
              >
                <Bell className="w-4 h-4" />
                <span>
                  Needs Info (<span className="tabular-nums">{needsInfoList.length}</span>)
                </span>
              </button>

              {meProfile.auth_type === "supabase" && (
                <button
                  onClick={handleLogout}
                  title="Sign out"
                  className="min-h-[40px] min-w-[40px] flex items-center justify-center rounded-lg text-tfc-linen/80 hover:text-tfc-linen hover:bg-white/10 transition"
                >
                  <LogOut className="w-4 h-4" />
                </button>
              )}
            </div>
          </div>
        </div>

      </header>

      {/* Main Content */}
      <main className="max-w-6xl mx-auto px-3 pt-4">
        <Suspense fallback={<FurnitureLoader variant="section" label="Loading module" />}>
          {domain === "attendance" && canAtt ? (
            <AttendancePortal me={meProfile} />
          ) : domain === "inventory" ? (
            <InventoryPortal
              inventoryData={inventoryData}
              canMunim={canMunim}
              onRefresh={() => refreshActiveDomain("inventory")}
              onOpenOrder={(projectId) => {
                switchDomain("production");
                setSelectedOrderId(projectId);
              }}
            />
          ) : domain === "production" || !canMunim ? (
            prodData?.me ? (
              <AllOrdersBoard
                lookups={prodData.lookups}
                people={prodData.people}
                orders={prodData.orders}
                inventoryItems={inventoryData?.items || prodData.inventory_items || []}
                selectedOrderId={selectedOrderId}
                onSelectOrder={setSelectedOrderId}
                canMunim={canMunim}
                onMutated={(opts) =>
                  refreshActiveDomain("production", {
                    refreshInventory: Boolean(opts?.refreshInventory),
                  })
                }
                onOptimisticPatchOrder={patchOrderOptimistically}
                onShowUndoToast={showUndoBanner}
              />
            ) : (
              <FurnitureLoader variant="section" label="Loading Production Board" />
            )
          ) : (
            <MunimPortal
              munimData={munimData}
              onRefresh={() => refreshActiveDomain("munim")}
              onOpenNeedsInfo={openNeedsInfoDrawer}
            />
          )}
        </Suspense>
      </main>

      {/* Roster Slide-Over */}
      {showRoster && (
        <Suspense fallback={null}>
          <RosterDrawer
            open={showRoster}
            onClose={() => setShowRoster(false)}
            people={prodData?.people || []}
            onSaved={() => refreshActiveDomain("production")}
          />
        </Suspense>
      )}

      {/* Persistent Omnichannel AI Command Bar + Needs Info Drawer */}
      {domain !== "attendance" && (
        <Suspense fallback={null}>
          <AgentCommandBar
            domainScope={domain}
            viewingProjectId={
              domain === "production" ? selectedOrderId : null
            }
            paymentAccounts={
              munimData?.payment_accounts || inventoryData?.payment_accounts || []
            }
            needsInfo={needsInfoList}
            showNeedsInfo={showNeedsInfo}
            onCloseNeedsInfo={() => setShowNeedsInfo(false)}
            onNeedsInfoUpdated={(fresh) => {
              setNeedsInfoList(fresh || []);
              setNeedsInfoLoaded(true);
              applyProdData((prev) => (prev ? { ...prev, needs_info: fresh } : prev));
            }}
            onAfterAgentMutation={() => refreshActiveDomain(domain)}
            onViewOrder={(projectId) => {
              switchDomain("production");
              setSelectedOrderId(projectId);
            }}
          />
        </Suspense>
      )}
    </div>
  );
}
