import tfcV10cIvoryUrl from "../assets/brand/tfc-v10c-ivory.svg";
import { formatDate } from "./format";

function loadLogoImage(src) {
  if (typeof Image === "undefined" || !src) return Promise.resolve(null);
  return new Promise((resolve) => {
    const img = new Image();
    const timer = setTimeout(() => resolve(null), 1500);
    img.onload = () => {
      clearTimeout(timer);
      resolve(img);
    };
    img.onerror = () => {
      clearTimeout(timer);
      resolve(null);
    };
    img.src = src;
  });
}

/**
 * Generate a clean, price-free vertical PNG Karigar Job Card and share via Web Share API
 * (or download as PNG fallback). Strictly omits all quotes, invoices, and balances.
 */
export async function shareKarigarJobCard({
  projectCode,
  customerArea,
  item,
  shopMistriName,
  siteMistriName,
  materials = [],
}) {
  const matLines = (materials || [])
    .slice(0, 10)
    .map((m) => {
      const q = Number(m.quantity || 0);
      const qFmt = Number.isInteger(q) ? q : q.toFixed(1);
      return `• ${m.material_name} — ${qFmt} ${m.unit || "pcs"}`;
    });
  const extraHeight = matLines.length > 0 ? 72 + matLines.length * 36 : 0;

  const width = 900;
  const padding = 48;
  const height = 860 + extraHeight;

  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");

  const logoImg = await loadLogoImage(tfcV10cIvoryUrl);

  // Warm Linen Cream background
  ctx.fillStyle = "#F6F1EA";
  ctx.fillRect(0, 0, width, height);

  // Deep Oxblood header band + Terracotta accent rule
  ctx.fillStyle = "#4F171A";
  ctx.fillRect(0, 0, width, 168);
  ctx.fillStyle = "#7A2B24";
  ctx.fillRect(0, 168, width, 4);

  if (logoImg) {
    ctx.drawImage(logoImg, width - padding - 148, 44, 148, 81);
  }

  const headerMaxWidth = width - padding * 2 - 176;

  ctx.fillStyle = "#EFE9E0";
  ctx.font = "bold 22px Inter, Helvetica Neue, Arial, sans-serif";
  ctx.fillText(
    `KARIGAR JOB CARD  •  #${projectCode}${customerArea ? ` (${customerArea})` : ""}`,
    padding,
    62,
    headerMaxWidth
  );

  const itemQtyNum = Number(item.quantity ?? 1);
  const itemQtyTag =
    Number.isFinite(itemQtyNum) && itemQtyNum !== 1
      ? ` (×${Number.isInteger(itemQtyNum) ? itemQtyNum : itemQtyNum.toFixed(2)})`
      : "";
  ctx.fillStyle = "#F6F1EA";
  ctx.font = "bold 40px Inter, Helvetica Neue, Arial, sans-serif";
  ctx.fillText(
    `${item.item_name || "Furniture Piece"}${itemQtyTag}`,
    padding,
    122,
    headerMaxWidth
  );

  let y = 228;
  const drawField = (label, value) => {
    ctx.fillStyle = "#7A2B24";
    ctx.font = "bold 19px Inter, Helvetica Neue, Arial, sans-serif";
    ctx.fillText(label.toUpperCase(), padding, y);
    ctx.fillStyle = "#3E1518";
    ctx.font = "28px Inter, Helvetica Neue, Arial, sans-serif";
    ctx.fillText(value || "—", padding, y + 36, width - padding * 2);
    y += 96;
  };

  drawField(
    "Shop Mistri (Production)",
    shopMistriName || item.assigned_karigar || "Unassigned"
  );
  drawField("Site Assembly Mistri", siteMistriName || "TBD at Dispatch");
  drawField("Target Date", formatDate(item.target_date));
  drawField("Dimensions", item.dimensions || "As per finalized sizing");
  drawField("Specs / Finish Notes", item.specs_notes || "Standard workshop finish");

  if (matLines.length > 0) {
    y += 8;
    ctx.fillStyle = "#7A2B24";
    ctx.font = "bold 19px Inter, Helvetica Neue, Arial, sans-serif";
    ctx.fillText("RAW MATERIALS", padding, y);
    y += 38;
    ctx.fillStyle = "#3E1518";
    ctx.font = "24px Inter, Helvetica Neue, Arial, sans-serif";
    for (const line of matLines) {
      ctx.fillText(line.slice(0, 58), padding, y, width - padding * 2);
      y += 36;
    }
  }

  ctx.fillStyle = "#D6C8B8";
  ctx.fillRect(padding, height - 88, width - padding * 2, 2);

  ctx.fillStyle = "#5D4D45";
  ctx.font = "18px Inter, Helvetica Neue, Arial, sans-serif";
  ctx.fillText(
    "Check finish & hardware with Head Karigar before bubble-wrap.",
    padding,
    height - 44,
    width - padding * 2 - 250
  );

  ctx.fillStyle = "#4F171A";
  ctx.font = "bold 16px Inter, Helvetica Neue, Arial, sans-serif";
  ctx.textAlign = "right";
  ctx.fillText("THE FURNITURE COMPANY", width - padding, height - 44);
  ctx.textAlign = "left";

  const blob = await new Promise((resolve) =>
    canvas.toBlob(resolve, "image/png")
  );
  const fileName = `${projectCode}_${(item.item_name || "item").replace(/\s+/g, "_")}_job_card.png`;
  const file = new File([blob], fileName, { type: "image/png" });

  if (navigator.canShare && navigator.canShare({ files: [file] })) {
    await navigator.share({
      title: `Job Card: ${item.item_name}`,
      files: [file],
    });
    return "shared";
  }

  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fileName;
  a.click();
  URL.revokeObjectURL(url);
  return "downloaded";
}
