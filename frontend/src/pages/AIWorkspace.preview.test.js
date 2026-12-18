import { makeStaticPreview } from "./AIWorkspace";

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
