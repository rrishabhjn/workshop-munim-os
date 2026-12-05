import { useEffect, useState } from "react";
import { Download, ExternalLink, Loader2, RefreshCw, X } from "lucide-react";
import { apiFetch, parseErrorMessage } from "../lib/api";

export default function MediaPreviewModal({ preview, onClose }) {
  const paths = (Array.isArray(preview?.paths) ? preview.paths : [])
    .map((p) => String(p || "").trim())
    .filter(Boolean);

  const [activeIdx, setActiveIdx] = useState(0);
  const [blobUrl, setBlobUrl] = useState("");
  const [blobMime, setBlobMime] = useState("");
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const [retryTick, setRetryTick] = useState(0);

  const safeIdx = activeIdx >= 0 && activeIdx < paths.length ? activeIdx : 0;
  const activePath = preview ? paths[safeIdx] || "" : "";

  useEffect(() => {
    setActiveIdx(preview?.initialIndex || 0);
  }, [preview]);

  useEffect(() => {
    if (!activePath) {
      setBlobUrl("");
      setBlobMime("");
      setLoading(false);
      setErrorMsg("");
      return undefined;
    }

    let cancelled = false;
    let createdUrl = "";
    setLoading(true);
    setErrorMsg("");
    setBlobUrl("");
    setBlobMime("");

    apiFetch(`/api/media/content?path=${encodeURIComponent(activePath)}`, {
      responseType: "blob",
    })
      .then((blob) => {
        if (cancelled) return;
        if (!blob || typeof URL?.createObjectURL !== "function") {
          throw new Error("Preview is unavailable in this browser.");
        }
        createdUrl = URL.createObjectURL(blob);
        setBlobUrl(createdUrl);
        setBlobMime(blob.type || "");
      })
      .catch((err) => {
        if (cancelled) return;
        setErrorMsg(parseErrorMessage(err, "Could not load attachment."));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
      if (createdUrl && typeof URL?.revokeObjectURL === "function") {
        URL.revokeObjectURL(createdUrl);
      }
    };
  }, [activePath, retryTick]);

  useEffect(() => {
    if (!preview) return undefined;
    function handleKeyDown(e) {
      if (e.key === "Escape") onClose?.();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [preview, onClose]);

  if (!preview || !activePath) return null;

  const isPdf =
    blobMime === "application/pdf" || activePath.toLowerCase().endsWith(".pdf");
  const fileName =
    activePath.split("/").pop() || (isPdf ? "invoice.pdf" : "attachment");

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={preview.title || "Document Preview"}
      onClick={onClose}
      className="fixed inset-0 z-[70] bg-black/60 flex items-center justify-center p-2 sm:p-4"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="bg-white rounded-xl border border-stone-200 w-full max-w-4xl max-h-[92vh] flex flex-col shadow-2xl overflow-hidden"
      >
        {/* Header */}
        <div className="px-4 py-3 border-b border-stone-200 flex items-center justify-between gap-2 flex-wrap bg-white">
          <div className="min-w-0">
            <h3 className="font-bold text-sm text-stone-900 truncate">
              {preview.title || "Invoice / Receipt"}
            </h3>
            {preview.subtitle && (
              <p className="text-xs text-stone-500 truncate">{preview.subtitle}</p>
            )}
          </div>

          <div className="flex items-center gap-1.5 flex-wrap shrink-0">
            <button
              type="button"
              disabled={loading || !blobUrl}
              onClick={() =>
                blobUrl && window.open(blobUrl, "_blank", "noopener,noreferrer")
              }
              className="min-h-[44px] px-3 rounded-lg border border-stone-300 bg-white hover:bg-stone-50 text-xs font-semibold text-stone-800 inline-flex items-center gap-1.5 disabled:opacity-50"
            >
              <ExternalLink className="w-3.5 h-3.5 shrink-0" />
              <span>Open in New Tab</span>
            </button>
            <a
              href={blobUrl || undefined}
              download={fileName}
              aria-disabled={!blobUrl}
              onClick={(e) => {
                if (!blobUrl) e.preventDefault();
              }}
              className={`min-h-[44px] px-3 rounded-lg border border-tfc-blush-border bg-tfc-blush hover:bg-tfc-blush/80 text-xs font-semibold text-tfc-oxblood inline-flex items-center gap-1.5 ${
                !blobUrl ? "opacity-50 pointer-events-none" : ""
              }`}
            >
              <Download className="w-3.5 h-3.5 shrink-0" />
              <span>Download</span>
            </a>
            <button
              type="button"
              aria-label="Close preview"
              onClick={onClose}
              className="min-h-[44px] min-w-[44px] flex items-center justify-center rounded-lg hover:bg-stone-100 text-stone-600"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Multi-file Switcher */}
        {paths.length > 1 && (
          <div className="px-4 py-2 border-b border-stone-200 bg-stone-50 flex items-center gap-1.5 flex-wrap">
            {paths.map((p, idx) => (
              <button
                key={p}
                type="button"
                onClick={() => setActiveIdx(idx)}
                className={`min-h-[38px] px-3 rounded-lg text-xs font-semibold tabular-nums transition ${
                  idx === safeIdx
                    ? "bg-tfc-oxblood text-tfc-linen"
                    : "bg-white border border-stone-200 text-stone-700 hover:bg-stone-100"
                }`}
              >
                File {idx + 1}
              </button>
            ))}
          </div>
        )}

        {/* Body */}
        <div className="flex-1 min-h-0 bg-stone-100 overflow-auto flex flex-col items-center justify-center p-2 sm:p-4">
          {loading ? (
            <div className="py-16 flex flex-col items-center gap-2 text-xs font-semibold text-stone-600">
              <Loader2 className="w-6 h-6 animate-spin text-tfc-oxblood" />
              <span>Loading document...</span>
            </div>
          ) : errorMsg ? (
            <div className="max-w-sm w-full bg-white border border-rose-200 rounded-xl p-5 text-center space-y-3">
              <div className="text-xs font-semibold text-rose-700 break-words">
                {errorMsg}
              </div>
              <button
                type="button"
                onClick={() => setRetryTick((t) => t + 1)}
                className="min-h-[44px] px-4 rounded-lg bg-tfc-oxblood text-tfc-linen text-xs font-bold inline-flex items-center gap-1.5"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                <span>Retry</span>
              </button>
            </div>
          ) : blobUrl ? (
            isPdf ? (
              <div className="w-full flex flex-col items-center gap-2">
                <iframe
                  src={blobUrl}
                  title={fileName}
                  className="w-full h-[75vh] bg-white rounded-lg border border-stone-200"
                />
                <p className="text-[11px] text-stone-500 text-center">
                  If PDF does not render inline on your device, tap{" "}
                  <button
                    type="button"
                    onClick={() =>
                      window.open(blobUrl, "_blank", "noopener,noreferrer")
                    }
                    className="font-semibold text-tfc-oxblood underline"
                  >
                    Open in New Tab
                  </button>
                  .
                </p>
              </div>
            ) : (
              <img
                src={blobUrl}
                alt={fileName}
                className="max-w-full max-h-[75vh] object-contain rounded-lg shadow-sm bg-white"
              />
            )
          ) : null}
        </div>
      </div>
    </div>
  );
}
