import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import LocationSplitPicker from "../components/attendance/LocationSplitPicker";
import SiteLaborAssignTab from "../components/munim/SiteLaborAssignTab";
import { buildLocationPayload, findDuplicateSplitLabels } from "../components/attendance/attendanceUtils";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("Attendance Split Warning & Munim Custom Site Relink UI", () => {
  it("warns inline on duplicate split locations and defaults + Add another location to custom when Factory exists", () => {
    function Harness() {
      const [val, setVal] = useState({
        splitEnabled: true,
        location_splits: [
          { location_mode: "factory", site_project_id: null, site_location: "factory", custom_text: "", hours: "4" },
          { location_mode: "custom", site_project_id: null, site_location: "Factory", custom_text: "Factory", hours: "4" },
        ],
      });
      return <LocationSplitPicker value={val} onChange={setVal} siteOptions={[]} />;
    }

    render(<Harness />);
    expect(screen.getByRole("alert")).toHaveTextContent(/Duplicate location in split/i);

    fireEvent.click(screen.getByRole("button", { name: /\+ Add another location/i }));
    const selects = screen.getAllByRole("combobox");
    expect(selects).toHaveLength(3);
    expect(selects[2].value).toBe("custom");

    const cleaned = buildLocationPayload(
      {
        splitEnabled: true,
        location_splits: [
          { location_mode: "custom", custom_text: "Factory", hours: "4" },
          { location_mode: "factory", hours: "4" },
        ],
      },
      "present"
    );
    expect(cleaned.location_splits[0].site_location).toBe("factory");
    expect(findDuplicateSplitLabels(cleaned.location_splits)).toEqual(["Factory"]);
  });

  it("renders Unlinked Custom Sites in SiteLaborAssignTab, supports Create New Site, and calls handleRelinkCustomSite", () => {
    const handleRelink = vi.fn();
    render(
      <SiteLaborAssignTab
        month="2026-12"
        isLocked={false}
        unpostedGroups={[]}
        unlinkedCustomSites={[
          { raw_label: "Ambura ji Beawar", row_count: 13, hours: 104, worker_count: 4 },
        ]}
        relinkingLabel=""
        handleRelinkCustomSite={handleRelink}
        orders={[{ id: "ord-1", customer_name: "Abhijit Ji", project_code: "PRJ-OCT-001" }]}
        salariedPeople={[]}
        summaryByPid={new Map()}
        tagWorkerId=""
        setTagWorkerId={vi.fn()}
        taggableAttendance={[]}
        selectedAttIds={[]}
        setSelectedAttIds={vi.fn()}
        tagProjectId=""
        setTagProjectId={vi.fn()}
        tagging={false}
        handleTagDays={vi.fn()}
      />
    );

    expect(screen.getByText(/Unlinked Custom Sites \(1\)/i)).toBeInTheDocument();
    const relinkBtn = screen.getByRole("button", { name: /Relink All/i });
    expect(relinkBtn).toBeDisabled();

    const orderSelect = screen.getByLabelText("Target order for Ambura ji Beawar");
    fireEvent.change(orderSelect, { target: { value: "__new__" } });

    const nameInput = screen.getByLabelText("New site name for Ambura ji Beawar");
    expect(nameInput.value).toBe("Ambura ji Beawar");
    fireEvent.change(nameInput, { target: { value: "Ambure Ji (Beawar)" } });
    expect(relinkBtn).not.toBeDisabled();

    fireEvent.click(relinkBtn);
    expect(handleRelink).toHaveBeenCalledWith({
      raw_label: "Ambura ji Beawar",
      target_project_id: null,
      new_site_name: "Ambure Ji (Beawar)",
    });
  });
});
