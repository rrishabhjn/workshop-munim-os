import { FileText, Image as ImageIcon } from "lucide-react";

export default function AttachmentButton({
  paths,
  title = "Invoice / Receipt",
  subtitle = "",
  onPreview,
  compact = false,
}) {
  const cleanPaths = (Array.isArray(paths) ? paths : [])
    .map((p) => String(p || "").trim())
    .filter(Boolean);

  if (cleanPaths.length === 0) return null;

  const allPdf = cleanPaths.every((p) => p.toLowerCase().endsWith(".pdf"));
  const allSupplier = cleanPaths.every((p) => p.startsWith("supplier_bills/"));
  const Icon = allPdf ? FileText : ImageIcon;

  let label;
  if (cleanPaths.length > 1) {
    label = allSupplier
      ? `Bills (${cleanPaths.length})`
      : `View Files (${cleanPaths.length})`;
  } else if (allPdf) {
    label = allSupplier ? "Bill PDF" : "View PDF";
  } else {
    label = allSupplier ? "Bill Photo" : "View Photo";
  }

  return (
    <button
      type="button"
      onClick={(e) => {
        e.stopPropagation();
        onPreview?.({
          paths: cleanPaths,
          initialIndex: 0,
          title,
          subtitle,
        });
      }}
      className={`${
        compact ? "min-h-[36px] px-2.5 text-[11px]" : "min-h-[44px] px-3 text-xs"
      } rounded-lg border border-tfc-blush-border bg-tfc-blush hover:bg-tfc-blush/80 font-semibold text-tfc-oxblood inline-flex items-center gap-1.5 shrink-0 transition`}
    >
      <Icon className="w-3.5 h-3.5 shrink-0" />
      <span>{label}</span>
    </button>
  );
}
