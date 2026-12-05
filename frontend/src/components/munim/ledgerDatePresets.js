function formatIstYmd(dateObj = new Date()) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(dateObj);
  const byType = Object.fromEntries(parts.map((p) => [p.type, p.value]));
  return `${byType.year}-${byType.month}-${byType.day}`;
}

function shiftYmdDays(ymd, deltaDays) {
  const [y, m, d] = ymd.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + deltaDays));
  return dt.toISOString().slice(0, 10);
}

function formatFyShort(startYear) {
  return `FY ${String(startYear).slice(-2)}–${String(startYear + 1).slice(-2)}`;
}

export function getLedgerDatePresets(nowDate = new Date()) {
  const todayYmd = formatIstYmd(nowDate);
  const [yStr, mStr] = todayYmd.split("-");
  const year = Number(yStr);
  const month = Number(mStr);
  const fyStart = month >= 4 ? year : year - 1;

  const presets = [
    {
      id: "this_month",
      label: "This Month",
      dateFrom: `${yStr}-${mStr}-01`,
      dateTo: todayYmd,
    },
    {
      id: "last_30d",
      label: "Last 30 Days",
      dateFrom: shiftYmdDays(todayYmd, -29),
      dateTo: todayYmd,
    },
    {
      id: "current_fy",
      label: formatFyShort(fyStart),
      dateFrom: `${fyStart}-04-01`,
      dateTo: `${fyStart + 1}-03-31`,
    },
  ];

  if (fyStart >= 2027) {
    presets.push({
      id: "last_fy",
      label: formatFyShort(fyStart - 1),
      dateFrom: `${fyStart - 1}-04-01`,
      dateTo: `${fyStart}-03-31`,
    });
  }

  presets.push(
    { id: "all", label: "All", dateFrom: "", dateTo: "" },
    { id: "custom", label: "Custom", dateFrom: "", dateTo: "" }
  );

  return presets;
}

export function resolvePresetRange(presetId, nowDate = new Date()) {
  const presets = getLedgerDatePresets(nowDate);
  const hit = presets.find((p) => p.id === presetId);
  if (!hit) {
    return { dateFrom: "", dateTo: "" };
  }
  return { dateFrom: hit.dateFrom, dateTo: hit.dateTo };
}
