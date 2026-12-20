import { analyzeProjectFiles } from "./AIWorkspace";
jest.mock("react-router-dom", () => ({ Link: "a" }));

describe("analyzeProjectFiles", () => {
  test("detects missing local assets", () => {
    const report = analyzeProjectFiles({
      "index.html": '<html><head><link rel="stylesheet" href="styles.css"></head><body><script src="app.js"></script></body></html>',
      "styles.css": "body { color: black; }",
    });
    expect(report.errorCount).toBe(1);
    expect(report.findings[0].title).toBe("Missing local asset");
  });

  test("recognises nested entry pages and resolves relative assets", () => {
    const report = analyzeProjectFiles({
      "site/index.html": '<html><head><link rel="stylesheet" href="./styles.css"></head></html>',
      "site/styles.css": "body { margin: 0; }",
    });
    expect(report.hasHtmlEntry).toBe(true);
    expect(report.errorCount).toBe(0);
  });

  test("explains framework projects without an HTML preview entry", () => {
    const report = analyzeProjectFiles({
      "package.json": '{"scripts":{"build":"vite build"}}',
      "src/App.jsx": "export default function App() { return null; }",
    });
    expect(report.hasHtmlEntry).toBe(false);
    expect(report.findings[0].detail).toContain("needs its framework build and runtime");
  });

  test("warns about restricted module scripts and forms", () => {
    const report = analyzeProjectFiles({
      "index.html": '<html><body><form><input></form><script type="module" src="app.js"></script></body></html>',
      "app.js": "console.log('ok')",
    });
    expect(report.warningCount).toBe(2);
  });

  test("handles empty projects", () => {
    const report = analyzeProjectFiles({});
    expect(report.fileCount).toBe(0);
    expect(report.hasHtmlEntry).toBe(false);
  });
});
