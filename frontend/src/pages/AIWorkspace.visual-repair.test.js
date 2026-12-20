import { createVisualIterationScreenshot, createVisualRepairRequest, getStaticPreviewBlocker } from "./AIWorkspace";
jest.mock("react-router-dom", () => ({ Link: "a" }));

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

describe("getStaticPreviewBlocker", () => {
  test("directs module-based framework projects to the live preview", () => {
    const blocker = getStaticPreviewBlocker({
      "index.html": '<div id="root"></div><script type="module" src="/src/main.jsx"></script>',
      "src/main.jsx": "createRoot(document.getElementById('root')).render(<App />);",
    });
    expect(blocker).toContain("JavaScript modules");
    expect(blocker).toContain("Select Run live preview");
    expect(blocker).toContain("isolated sandbox");
  });

  test("allows a plain static HTML page to use the preview", () => {
    expect(getStaticPreviewBlocker({ "index.html": "<h1>Hello</h1>" })).toBe("");
  });

  test("reports a missing HTML entry page", () => {
    expect(getStaticPreviewBlocker({ "src/App.jsx": "export default App" })).toContain("No index.html");
  });
});

describe("createVisualIterationScreenshot", () => {
  test("converts a browser-test screenshot into a bounded desktop inspection payload", () => {
    expect(createVisualIterationScreenshot({ screenshot_base64: "a".repeat(32) }).mime_type).toBe("image/jpeg");
    expect(createVisualIterationScreenshot({ screenshot_base64: "a".repeat(32) }).viewport).toBe("desktop");
  });

  test("does not start visual inspection when the browser test has no screenshot", () => {
    expect(createVisualIterationScreenshot(null)).toBeNull();
    expect(createVisualIterationScreenshot({ screenshot_base64: "" })).toBeNull();
  });
});
