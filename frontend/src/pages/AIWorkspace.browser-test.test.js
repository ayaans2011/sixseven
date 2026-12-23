import { act } from "react";
import { createRoot } from "react-dom/client";
import AIWorkspace from "./AIWorkspace";
import api from "@/lib/api";
import { toast } from "sonner";

jest.mock("react-router-dom", () => ({ Link: "a" }));
jest.mock("@/lib/api", () => ({
  __esModule: true,
  default: { get: jest.fn(), post: jest.fn(), put: jest.fn() },
  formatApiErrorDetail: (detail) => detail || "",
}));
jest.mock("sonner", () => ({
  toast: { success: jest.fn(), error: jest.fn(), info: jest.fn() },
}));

describe("AIWorkspace browser-test button", () => {
  let container;
  let root;
  let browserTestError;
  let browserTestQueued;

  beforeEach(() => {
    globalThis.IS_REACT_ACT_ENVIRONMENT = true;
    browserTestError = null;
    browserTestQueued = false;
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
    api.get.mockImplementation((path) => {
      if (path === "/ai/projects") return Promise.resolve({ data: [{ id: "project-1", title: "Test", project_type: "multi_file" }] });
      if (path === "/ai/usage") return Promise.resolve({ data: {} });
      if (path === "/ai/credits/wallet") return Promise.resolve({ data: { balance: 0 } });
      if (path === "/ai/projects/project-1/files") {
        return Promise.resolve({ data: { id: "project-1", title: "Test", files: { "index.html": "<h1>Preview</h1>" } } });
      }
      if (path === "/ai/projects/project-1/browser-test/job-1") {
        return Promise.resolve({ data: {
          job_id: "job-1", status: "completed",
          report: { status: "passed", http_status: 200, visible_content_count: 1 },
        } });
      }
      if (path.endsWith("/autonomous-repair-jobs/latest")) return Promise.resolve({ data: { job: null } });
      return Promise.reject(new Error(`Unexpected GET ${path}`));
    });
    api.put.mockImplementation(() => Promise.resolve({ data: { files: { "index.html": "<h1>Preview</h1>" } } }));
    api.post.mockImplementation((path) => {
      if (path.endsWith("/preview")) {
        return Promise.resolve({ data: { preview_url: "https://preview.example.test/", build_status: "not_applicable" } });
      }
      if (path.endsWith("/browser-test")) {
        if (browserTestError) return Promise.reject(browserTestError);
        if (browserTestQueued) return Promise.resolve({ data: { job_id: "job-1", status: "queued" } });
        return Promise.resolve({ data: { status: "passed", http_status: 200, visible_content_count: 1 } });
      }
      return Promise.reject(new Error(`Unexpected POST ${path}`));
    });
  });

  afterEach(async () => {
    await act(async () => root.unmount());
    container.remove();
    delete globalThis.IS_REACT_ACT_ENVIRONMENT;
    jest.clearAllMocks();
  });

  const click = async (testId) => {
    await act(async () => {
      container.querySelector(`[data-testid="${testId}"]`).dispatchEvent(
        new MouseEvent("click", { bubbles: true })
      );
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
  };

  test("clicking Run browser test submits the browser-test request", async () => {
    await act(async () => root.render(<AIWorkspace />));
    await click("ai-project-project-1");
    await click("ai-live-preview-button");
    expect(api.post.mock.calls.filter(([path]) => path.endsWith("/browser-test"))).toHaveLength(1);

    await click("ai-playwright-browser-test");

    expect(api.post.mock.calls.filter(([path]) => path.endsWith("/browser-test"))).toHaveLength(2);
  });

  test("shows actionable feedback when the API cannot be reached", async () => {
    await act(async () => root.render(<AIWorkspace />));
    await click("ai-project-project-1");
    await click("ai-live-preview-button");
    browserTestError = Object.assign(new Error("Network Error"), { request: {} });

    await click("ai-playwright-browser-test");

    expect(toast.error).toHaveBeenCalledWith(
      "Browser test could not reach the API. Check the connection and retry."
    );
    expect(container.textContent).toContain("Browser test could not reach the API.");
  });

  test("shows the HTTP status when the server returns no error detail", async () => {
    await act(async () => root.render(<AIWorkspace />));
    await click("ai-project-project-1");
    await click("ai-live-preview-button");
    browserTestError = Object.assign(new Error("Request failed"), {
      response: { status: 502, data: {} },
    });

    await click("ai-playwright-browser-test");

    expect(toast.error).toHaveBeenCalledWith("Browser test request failed (HTTP 502).");
    expect(container.textContent).toContain("Browser test request failed (HTTP 502).");
  });

  test("polls a queued browser test and displays its completed report", async () => {
    await act(async () => root.render(<AIWorkspace />));
    await click("ai-project-project-1");
    await click("ai-live-preview-button");
    browserTestQueued = true;

    await click("ai-playwright-browser-test");

    expect(api.get).toHaveBeenCalledWith("/ai/projects/project-1/browser-test/job-1");
    expect(container.textContent).toContain("Smoke test passed");
  });
});
