import { analyzeProjectFiles, getStaticPreviewBlocker, LIVE_PREVIEW_IFRAME_SANDBOX, makeStaticPreview } from "./AIWorkspace";
jest.mock("react-router-dom", () => ({ Link: "a" }));

describe("makeStaticPreview", () => {
  test("allows only the isolated preview base URL", () => {
    const html = makeStaticPreview({
      "index.html": "<!doctype html><html><head></head><body>Preview</body></html>",
    });

    expect(html).toContain('<base href="https://zeroaxis-preview.invalid/">');
    expect(html).toContain("base-uri https://zeroaxis-preview.invalid");
    expect(html).not.toContain("base-uri 'none'");
  });

  test("inlines local styles and scripts while keeping network access blocked", () => {
    const html = makeStaticPreview({
      "index.html": '<html><head><link rel="stylesheet" href="./styles.css"></head><body><script src="./app.js"></script></body></html>',
      "styles.css": "body { color: rgb(1, 2, 3); }",
      "app.js": "window.previewReady = true;",
    });

    expect(html).toContain("body { color: rgb(1, 2, 3); }");
    expect(html).toContain("window.previewReady = true;");
    expect(html).toContain("connect-src 'none'");
    expect(html).not.toContain('src="./app.js"');
  });
});

describe("analyzeProjectFiles", () => {
  test("detects missing local imports before a build is attempted", () => {
    const report = analyzeProjectFiles({
      "package.json": JSON.stringify({ scripts: { build: "vite build" }, dependencies: { react: "19.0.0" } }),
      "src/main.jsx": 'import App from "./App"; import "./missing.css";',
      "src/App.jsx": "export default function App() { return <main />; }",
    });
    expect(report.errorCount).toBe(1);
    expect(report.findings.some((item) => item.title === "Unresolved local import" && item.detail.includes("./missing.css"))).toBe(true);
  });

  test("warns when React router providers are declared in multiple source files", () => {
    const report = analyzeProjectFiles({
      "package.json": JSON.stringify({ scripts: { build: "vite build" }, dependencies: { react: "19.0.0", "react-router-dom": "7.0.0" } }),
      "src/main.jsx": 'import { BrowserRouter } from "react-router-dom"; export default () => <BrowserRouter />;',
      "src/App.jsx": 'import { BrowserRouter } from "react-router-dom"; export default () => <BrowserRouter />;',
    });
    expect(report.findings.some((item) => item.title === "Possible duplicate React routers")).toBe(true);
  });

  test("reports malformed package manifests as errors", () => {
    const report = analyzeProjectFiles({
      "package.json": "{ invalid json",
      "src/main.jsx": "export default 1;",
    });
    expect(report.errorCount).toBeGreaterThan(0);
    expect(report.findings.some((item) => item.title === "Invalid package.json")).toBe(true);
  });

  test("warns about imported packages missing from the manifest", () => {
    const report = analyzeProjectFiles({
      "package.json": JSON.stringify({ scripts: { build: "vite build" }, dependencies: { react: "19.0.0" } }),
      "src/main.jsx": 'import React from "react"; import { motion } from "framer-motion";',
    });
    expect(report.findings.some((item) => item.title === "Packages missing from package.json" && item.detail.includes("framer-motion"))).toBe(true);
  });
});


describe("getStaticPreviewBlocker", () => {
  test("directs JavaScript module projects to the live framework preview", () => {
    const message = getStaticPreviewBlocker({
      "index.html": '<html><body><script type="module" src="/src/main.jsx"></script></body></html>',
      "package.json": JSON.stringify({ scripts: { dev: "vite", build: "vite build" } }),
      "src/main.jsx": "createRoot(document.getElementById('root')).render(<App />);",
    });

    expect(message).toContain("Select Run live preview");
    expect(message).toContain("isolated sandbox");
    expect(message).not.toContain("current preview only supports static HTML");
  });

  test("keeps a clear instruction for projects without an HTML entry file", () => {
    const message = getStaticPreviewBlocker({
      "package.json": JSON.stringify({ scripts: { dev: "vite" } }),
      "src/main.jsx": "export default function App() { return null; }",
    });

    expect(message).toContain("Select Run live preview");
  });
});


describe("live preview iframe security", () => {
  test("allows scripts and same-origin module assets inside the isolated Daytona origin", () => {
    expect(LIVE_PREVIEW_IFRAME_SANDBOX).toBe("allow-scripts allow-forms allow-same-origin");
  });
});
