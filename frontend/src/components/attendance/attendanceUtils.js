export function currentMonthIST() {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
  })
    .format(new Date())
    .slice(0, 7);
}

export function currentDateIST() {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

export function parseYmdUTC(ymd) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(ymd || "").trim());
  if (!m) return null;
  return new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
}

export function shiftYmd(ymd, deltaDays) {
  const dt = parseYmdUTC(ymd);
  if (!dt) return ymd;
  dt.setUTCDate(dt.getUTCDate() + deltaDays);
  return dt.toISOString().slice(0, 10);
}

export function formatReadableDate(ymd, includeYear = true) {
  const dt = parseYmdUTC(ymd);
  if (!dt) return String(ymd || "");
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "UTC",
    weekday: "short",
    day: "numeric",
    month: "short",
    ...(includeYear ? { year: "numeric" } : {}),
  }).format(dt);
}

export function formatDayShort(ymd) {
  const dt = parseYmdUTC(ymd);
  if (!dt) return String(ymd || "");
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "UTC",
    weekday: "short",
  }).format(dt);
}

export function formatHhmm(val) {
  const s = String(val || "").trim();
  return s.length >= 5 ? s.slice(0, 5) : s;
}

export function formatExtraMinutes(mins) {
  const n = Number(mins || 0);
  if (n === 0) return "0h";
  const sign = n > 0 ? "+" : "-";
  const abs = Math.abs(Math.round(n));
  const h = Math.floor(abs / 60);
  const m = abs % 60;
  if (m === 0) return `${sign}${h}h`;
  if (h === 0) return `${sign}${m}m`;
  return `${sign}${h}h ${m}m`;
}

export function formatNetHours(mins) {
  if (mins === null || mins === undefined) return "—";
  const n = Math.max(0, Number(mins || 0));
  const h = Math.floor(n / 60);
  const m = n % 60;
  return m === 0 ? `${h}h` : `${h}h ${m}m`;
}

export function parseHhmmToMin(hhmm) {
  if (!hhmm || typeof hhmm !== "string") return null;
  const parts = hhmm.trim().split(":");
  if (parts.length < 2) return null;
  const h = Number(parts[0]);
  const m = Number(parts[1]);
  if (!Number.isInteger(h) || !Number.isInteger(m) || h < 0 || h > 23 || m < 0 || m > 59) {
    return null;
  }
  return h * 60 + m;
}

export function previewCellMath(status, startHhmm, endHhmm, lunchOverride) {
  if (status === "absent") return { worked: 0, extra: 0, lunch: 0, label: "Absent" };
  if (status === "paid_holiday") return { worked: 480, extra: 0, lunch: 0, label: "Holiday (8h)" };
  const s = parseHhmmToMin(startHhmm);
  const e = parseHhmmToMin(endHhmm);
  if (status === "incomplete" || s === null || e === null || e <= s) {
    return { worked: null, extra: 0, lunch: 0, label: "Needs out-time" };
  }
  const gross = e - s;
  const defaultLunch = gross > 300 ? 60 : 0;
  const lunch =
    lunchOverride !== null && lunchOverride !== undefined && lunchOverride !== ""
      ? Math.max(0, Number(lunchOverride))
      : defaultLunch;
  const worked = Math.max(gross - lunch, 0);
  const extra = worked - 480;
  return {
    worked,
    extra,
    lunch,
    label: `${formatNetHours(worked)} (${formatExtraMinutes(extra)})`,
  };
}

export function normalizeEditableCell(cell) {
  return {
    ...cell,
    approved: cell.approved !== false,
    attendance_status: cell.attendance_status || "present",
    start_time_local: formatHhmm(cell.start_time_local),
    end_time_local: formatHhmm(cell.end_time_local),
    lunch_minutes: cell.lunch_minutes ?? 60,
    note: cell.note || "",
  };
}

export function formatWorkerLabel(workerOrName, hindiName = null) {
  if (!workerOrName) return "";
  if (typeof workerOrName === "object") {
    const name = workerOrName.full_name || workerOrName.matched_name || "";
    const hn = workerOrName.hindi_name;
    return hn ? `${name} (${hn})` : name;
  }
  return hindiName ? `${workerOrName} (${hindiName})` : workerOrName;
}

export function inferLocationState(row, siteOptions = []) {
  const splitsRaw = Array.isArray(row?.location_splits) ? row.location_splits : [];
  if (splitsRaw.length > 0) {
    return {
      splitEnabled: true,
      location_mode: "factory",
      site_project_id: null,
      site_location: "factory",
      custom_text: "",
      location_splits: splitsRaw.map((leg) => {
        const matchedSite = leg.site_project_id
          ? siteOptions.find((s) => s.id === leg.site_project_id)
          : null;
        if (leg.site_project_id && matchedSite) {
          return {
            location_mode: `site:${matchedSite.id}`,
            site_project_id: matchedSite.id,
            site_location: matchedSite.label,
            custom_text: "",
            hours: String(leg.hours ?? ""),
          };
        }
        const loc = (leg.site_location || "factory").trim();
        const isFactory = loc.toLowerCase() === "factory";
        return {
          location_mode: isFactory ? "factory" : "custom",
          site_project_id: null,
          site_location: isFactory ? "factory" : loc,
          custom_text: isFactory ? "" : loc,
          hours: String(leg.hours ?? ""),
        };
      }),
    };
  }
  if (row?.site_project_id) {
    const matched = siteOptions.find((s) => s.id === row.site_project_id);
    if (matched) {
      return {
        splitEnabled: false,
        location_mode: `site:${matched.id}`,
        site_project_id: matched.id,
        site_location: matched.label,
        custom_text: "",
        location_splits: [],
      };
    }
    const fallbackLabel = (row.site_location || "").trim();
    return {
      splitEnabled: false,
      location_mode: "custom",
      site_project_id: null,
      site_location: fallbackLabel || "site",
      custom_text: fallbackLabel || "site",
      location_splits: [],
    };
  }
  const loc = (row?.site_location || "factory").trim();
  if (loc && loc.toLowerCase() !== "factory") {
    return {
      splitEnabled: false,
      location_mode: "custom",
      site_project_id: null,
      site_location: loc,
      custom_text: loc,
      location_splits: [],
    };
  }
  return {
    splitEnabled: false,
    location_mode: "factory",
    site_project_id: null,
    site_location: "factory",
    custom_text: "",
    location_splits: [],
  };
}

export function normalizeCustomLocationLabel(raw) {
  const txt = String(raw || "").trim();
  if (!txt) return "";
  return txt.toLowerCase() === "factory" ? "factory" : txt;
}

export function findDuplicateSplitLabels(splits = []) {
  if (!Array.isArray(splits) || splits.length < 2) return [];
  const counts = new Map();
  const labels = new Map();
  for (const leg of splits) {
    if (!leg) continue;
    if (leg.hours !== undefined && leg.hours !== "" && Number(leg.hours) <= 0) continue;
    let key = null;
    let label = null;
    if (leg.site_project_id || leg.location_mode?.startsWith("site:")) {
      const sid = String(leg.site_project_id || leg.location_mode.slice(5) || "").trim();
      if (!sid) continue;
      key = `site:${sid}`;
      label = String(leg.site_location || "Customer Site").trim() || "Customer Site";
    } else if (leg.location_mode === "custom") {
      const norm = normalizeCustomLocationLabel(leg.custom_text ?? leg.site_location);
      if (!norm) continue;
      key = norm === "factory" ? "factory" : `custom:${norm.toLowerCase()}`;
      label = norm === "factory" ? "Factory" : norm;
    } else if (leg.location_mode === "factory") {
      key = "factory";
      label = "Factory";
    } else {
      const norm = normalizeCustomLocationLabel(leg.site_location) || "factory";
      key = norm === "factory" ? "factory" : `custom:${norm.toLowerCase()}`;
      label = norm === "factory" ? "Factory" : norm;
    }
    counts.set(key, (counts.get(key) || 0) + 1);
    if (!labels.has(key)) labels.set(key, label);
  }
  const dups = [];
  for (const [k, cnt] of counts.entries()) {
    if (cnt > 1) dups.push(labels.get(k));
  }
  return dups;
}

export function buildLocationPayload(locState, status) {
  if (status === "absent" || status === "paid_holiday") {
    return { site_location: "factory", site_project_id: null, location_splits: [] };
  }
  if (locState?.splitEnabled) {
    const cleaned = (locState.location_splits || [])
      .map((leg) => {
        const hrs = Number(leg.hours || 0);
        if (!Number.isFinite(hrs) || hrs <= 0) return null;
        if (leg.location_mode?.startsWith("site:") && leg.site_project_id) {
          return {
            site_project_id: leg.site_project_id,
            site_location: leg.site_location || "site",
            hours: Math.round(hrs * 100) / 100,
          };
        }
        const txt =
          leg.location_mode === "custom"
            ? normalizeCustomLocationLabel(leg.custom_text || leg.site_location) || "factory"
            : "factory";
        return {
          site_project_id: null,
          site_location: txt,
          hours: Math.round(hrs * 100) / 100,
        };
      })
      .filter(Boolean);
    if (cleaned.length > 0) {
      return { site_location: null, site_project_id: null, location_splits: cleaned };
    }
  }
  if (locState?.location_mode?.startsWith("site:") && locState?.site_project_id) {
    return {
      site_location: locState.site_location || "site",
      site_project_id: locState.site_project_id,
      location_splits: [],
    };
  }
  const singleLoc =
    locState?.location_mode === "custom"
      ? normalizeCustomLocationLabel(locState.custom_text || locState.site_location) || "factory"
      : "factory";
  return { site_location: singleLoc, site_project_id: null, location_splits: [] };
}

export function selectModeChange(mode, siteOptions) {
  if (mode.startsWith("site:")) {
    const pid = mode.slice(5);
    const opt = siteOptions.find((s) => s.id === pid);
    return {
      location_mode: mode,
      site_project_id: pid,
      site_location: opt?.label || "site",
      custom_text: "",
    };
  }
  if (mode === "custom") {
    return {
      location_mode: "custom",
      site_project_id: null,
      site_location: "",
      custom_text: "",
    };
  }
  return {
    location_mode: "factory",
    site_project_id: null,
    site_location: "factory",
    custom_text: "",
  };
}
