import { createVisualRepairRequest } from "./AIWorkspace";

describe("createVisualRepairRequest", () => {
  test("builds a bounded repair request from actionable findings", () => {
    const request = createVisualRepairRequest({
      score: 62,
      summary: "The layout feels crowded.",
      findings: [
        { severity: "good", title: "Clear logo", detail: "Visible", recommendation: "Keep it" },
        { severity: "high", title: "Weak contrast", detail: "Body text is hard to read.", recommendation: "Increase text contrast." },
      ],
    });

    expect(request.instruction).toContain("Preserve the existing page structure");
    expect(request.error_message).toContain("62/100");
    expect(request.error_message).toContain("Weak contrast");
    expect(request.error_message).not.toContain("Clear logo");
    expect(request.error_message.length).toBeLessThanOrEqual(7800);
  });

  test("returns null when there are no actionable findings", () => {
    expect(createVisualRepairRequest({ findings: [] })).toBeNull();
    expect(createVisualRepairRequest({
      findings: [{ severity: "good", title: "Good", detail: "Looks good", recommendation: "Keep" }],
    })).toBeNull();
  });

  test("limits the number of findings sent to the repair model", () => {
    const findings = Array.from({ length: 12 }, (_, index) => ({
      severity: "medium", title: `Finding ${index}`, detail: "Spacing issue", recommendation: "Adjust spacing",
    }));
    const request = createVisualRepairRequest({ findings });
    expect(request.error_message).toContain("Finding 7");
    expect(request.error_message).not.toContain("Finding 8");
  });
});
