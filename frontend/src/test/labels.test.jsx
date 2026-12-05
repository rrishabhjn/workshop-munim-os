import { describe, expect, it } from "vitest";
import {
  formatAttendanceStatus,
  formatGoalStatus,
  formatPersonType,
  formatRateSource,
  formatStageCode,
  formatTrackLabel,
  formatUploadStatus,
  formatVendorKind,
  formatZohoSyncStatus,
} from "../lib/labels";

describe("labels helpers", () => {
  it("formats goal statuses and falls back to Title Case", () => {
    expect(formatGoalStatus("awaiting_confirmation")).toBe("Ready to Confirm");
    expect(formatGoalStatus("gathering_info")).toBe("Needs Detail");
    expect(formatGoalStatus("needs_error_fix")).toBe("Needs Fix");
    expect(formatGoalStatus("parked_for_clerk")).toBe("For Clerk");
    expect(formatGoalStatus("completed")).toBe("Done");
    expect(formatGoalStatus("discarded")).toBe("Discarded");
    expect(formatGoalStatus("custom_pending_state")).toBe("Custom Pending State");
    expect(formatGoalStatus("")).toBe("");
    expect(formatGoalStatus(null)).toBe("");
  });

  it("formats person types and vendor kinds cleanly", () => {
    expect(formatPersonType("salaried_karigar")).toBe("Salaried Karigar");
    expect(formatPersonType("contractor_mistri")).toBe("Contractor Mistri");
    expect(formatPersonType("operator")).toBe("Office Staff");
    expect(formatPersonType("helper_trainee")).toBe("Helper Trainee");
    expect(formatPersonType(undefined)).toBe("");

    expect(formatVendorKind("supplier")).toBe("Supplier");
    expect(formatVendorKind("contractor")).toBe("Contractor");
    expect(formatVendorKind("other_party")).toBe("Other Party");
    expect(formatVendorKind("")).toBe("");
  });

  it("formats Zoho sync statuses and rate sources", () => {
    expect(formatZohoSyncStatus("synced")).toBe("Synced");
    expect(formatZohoSyncStatus("rate_pending")).toBe("Rate Pending");
    expect(formatZohoSyncStatus("opening_pending")).toBe("Opening Pending");
    expect(formatZohoSyncStatus("not_applicable")).toBe("Local Only");
    expect(formatZohoSyncStatus("failed")).toBe("Sync Failed");
    expect(formatZohoSyncStatus("voided")).toBe("Voided");
    expect(formatZohoSyncStatus("retrying_later")).toBe("Retrying Later");
    expect(formatZohoSyncStatus(null)).toBe("");

    expect(formatRateSource("salary_prorata")).toBe("Monthly salary");
    expect(formatRateSource("override_daily")).toBe("Custom daily rate");
    expect(formatRateSource("manual")).toBe("Manual rate");
    expect(formatRateSource("piece_work")).toBe("Piece Work");
    expect(formatRateSource("")).toBe("");
  });

  it("formats attendance statuses, upload statuses, and track labels", () => {
    expect(formatAttendanceStatus("present")).toBe("Present");
    expect(formatAttendanceStatus("absent")).toBe("Absent");
    expect(formatAttendanceStatus("paid_holiday")).toBe("Paid Holiday");
    expect(formatAttendanceStatus("incomplete")).toBe("Incomplete");
    expect(formatAttendanceStatus("half_day")).toBe("Half Day");
    expect(formatAttendanceStatus("")).toBe("");

    expect(formatUploadStatus("draft")).toBe("Draft");
    expect(formatUploadStatus("committed")).toBe("Saved");
    expect(formatUploadStatus("queued_scan")).toBe("Queued Scan");
    expect(formatUploadStatus(null)).toBe("");

    expect(formatTrackLabel("pipeline")).toBe("Order");
    expect(formatTrackLabel("material")).toBe("Materials");
    expect(formatTrackLabel("item")).toBe("Item");
    expect(formatTrackLabel("sub_track")).toBe("Sub Track");
    expect(formatTrackLabel("")).toBe("");
  });

  it("prefers lookup labels for stage codes and falls back gracefully", () => {
    const lookups = {
      pipeline_stages: [{ code: "execution", label: "Factory Floor" }],
      material_stages: [{ code: "all_in_shop", label: "Maal In Shop" }],
      item_stages: [{ code: "at_site", label: "Delivered at Site" }],
    };

    expect(formatStageCode("pipeline", "execution", lookups)).toBe("Factory Floor");
    expect(formatStageCode("material", "all_in_shop", lookups)).toBe("Maal In Shop");
    expect(formatStageCode("item", "at_site", lookups)).toBe("Delivered at Site");

    expect(formatStageCode("pipeline", "quoted_awaiting_advance", lookups)).toBe(
      "Quoted (Awaiting Advance)"
    );
    expect(formatStageCode("material", "ordered_pending")).toBe("Ordered (Pending)");
    expect(formatStageCode("item", "qc_done")).toBe("QC Done");
    expect(formatStageCode("pipeline", "custom_stage")).toBe("Custom Stage");
    expect(formatStageCode("pipeline", "")).toBe("");
  });
});
