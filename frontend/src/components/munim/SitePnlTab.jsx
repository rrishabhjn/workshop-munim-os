import { useEffect, useState } from "react";
import { BarChart3, ReceiptText } from "lucide-react";
import { apiFetch, parseErrorMessage } from "../../lib/api";
import { formatINR } from "../../lib/format";
import { toast } from "../../lib/toast";
import AssignExpenseModal from "./AssignExpenseModal";
import AssignExpensesView from "./AssignExpensesView";
import SitePnlListView from "./SitePnlListView";

export default function SitePnlTab({ onMutated }) {
  const [subView, setSubView] = useState("sites");
  const [statusFilter, setStatusFilter] = useState("active");
  const [pnlData, setPnlData] = useState(null);
  const [assignData, setAssignData] = useState(null);
  const [loadingPnl, setLoadingPnl] = useState(false);
  const [loadingAssign, setLoadingAssign] = useState(false);
  const [error, setError] = useState("");
  const [modalTarget, setModalTarget] = useState(null);

  async function loadPnl(status = statusFilter) {
    setLoadingPnl(true);
    setError("");
    try {
      const res = await apiFetch(
        `/api/munim/site-pnl?status=${encodeURIComponent(status)}`
      );
      setPnlData(res);
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed loading Site P&L.");
      setError(msg);
      toast.error(msg);
    } finally {
      setLoadingPnl(false);
    }
  }

  async function loadAssignQueue() {
    setLoadingAssign(true);
    setError("");
    try {
      const res = await apiFetch("/api/munim/site-expenses/assign-queue");
      setAssignData(res);
    } catch (err) {
      const msg = parseErrorMessage(err, "Failed loading unassigned expenses.");
      setError(msg);
      toast.error(msg);
    } finally {
      setLoadingAssign(false);
    }
  }

  useEffect(() => {
    loadPnl(statusFilter);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [statusFilter]);

  useEffect(() => {
    if (subView === "assign" && !assignData) {
      loadAssignQueue();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [subView]);

  async function handleAfterMutation() {
    await Promise.all([loadPnl(statusFilter), loadAssignQueue()]);
    onMutated?.();
  }

  const unassignedTotal = Number(
    assignData?.unassigned_total_inr ??
      pnlData?.summary?.unassigned_total_inr ??
      0
  );
  const orders = assignData?.orders || pnlData?.orders || [];

  return (
    <div className="space-y-4">
      {/* Clean 2-Pill Switcher */}
      <div className="inline-flex items-center gap-1.5 bg-stone-100 p-1 rounded-xl border border-stone-200 flex-wrap">
        <button
          type="button"
          onClick={() => setSubView("sites")}
          className={`min-h-[44px] px-4 rounded-lg text-xs font-bold inline-flex items-center gap-1.5 transition cursor-pointer ${
            subView === "sites"
              ? "bg-white text-tfc-oxblood shadow-sm"
              : "text-stone-600 hover:text-stone-900"
          }`}
        >
          <BarChart3 className="w-4 h-4 shrink-0" />
          <span>Sites</span>
        </button>
        <button
          type="button"
          onClick={() => setSubView("assign")}
          className={`min-h-[44px] px-4 rounded-lg text-xs font-bold inline-flex items-center gap-1.5 tabular-nums transition cursor-pointer ${
            subView === "assign"
              ? "bg-white text-tfc-oxblood shadow-sm"
              : "text-stone-600 hover:text-stone-900"
          }`}
        >
          <ReceiptText className="w-4 h-4 shrink-0" />
          <span>Assign Expenses ({formatINR(unassignedTotal)})</span>
        </button>
      </div>

      {error && (
        <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800">
          {error}
        </div>
      )}

      {subView === "sites" ? (
        <SitePnlListView
          summary={pnlData?.summary}
          sites={pnlData?.sites || []}
          loading={loadingPnl}
          statusFilter={statusFilter}
          onChangeStatus={setStatusFilter}
          onJumpToAssign={() => setSubView("assign")}
        />
      ) : (
        <AssignExpensesView
          assignData={assignData}
          loading={loadingAssign}
          onOpenAssignModal={setModalTarget}
          onMutated={handleAfterMutation}
        />
      )}

      <AssignExpenseModal
        target={modalTarget}
        orders={orders}
        onClose={() => setModalTarget(null)}
        onSaved={handleAfterMutation}
      />
    </div>
  );
}
