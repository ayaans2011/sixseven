import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, ArrowUpRight, Code2, Download, FolderOpen, Loader2, Monitor, Save, Sparkles, FileCode2, RefreshCw, Smartphone, Tablet, Wallet, CreditCard } from "lucide-react";
import { toast } from "sonner";
import api, { formatApiErrorDetail } from "@/lib/api";

// Keep relative asset URLs inside the isolated preview document.
const PREVIEW_BASE = '<base href="https://zeroaxis-preview.invalid/">';

export const LIVE_PREVIEW_IFRAME_SANDBOX = "allow-scripts allow-forms allow-same-origin";

export function estimateMultiFileGenerationCost(prompt = "") {
  const value = String(prompt || "").toLowerCase();
  let score = value.length > 1200 ? 2 : value.length > 500 ? 1 : 0;
  const groups = [
    ["backend", "database", "api", "authentication", "auth", "postgres", "mongodb", "payments"],
    ["dashboard", "admin panel", "real-time", "realtime", "websocket", "role-based", "multi-tenant", "integration"],
    ["e-commerce", "ecommerce", "booking", "workflow", "analytics", "multi-page", "multilingual", "upload"],
  ];
  for (const terms of groups) if (terms.some((term) => value.includes(term))) score += 2;
  const multiplier = score >= 6 ? 6 : score >= 4 ? 4 : score >= 2 ? 2 : 1;
  return { multiplier, amount: 4.5 * multiplier };
}


export function createVisualRepairRequest(report) {
  if (!report || !Array.isArray(report.findings)) return null;
  const actionable = report.findings
    .filter((finding) => finding && finding.severity !== "good"
      && typeof finding.title === "string"
      && typeof finding.detail === "string"
      && typeof finding.recommendation === "string")
    .slice(0, 8);
  if (!actionable.length) return null;
  const error_message = [
    `Visual quality estimate: ${Number.isFinite(report.score) ? report.score : "not scored"}/100`,
    typeof report.summary === "string" ? report.summary : "",
    ...actionable.map((finding, index) =>
      `${index + 1}. [${finding.severity}] ${finding.title}: ${finding.detail} Recommendation: ${finding.recommendation}`
    ),
  ].filter(Boolean).join("\n").slice(0, 7800);
  return {
    instruction: "Improve the visual design based on the supplied screenshot-inspection findings. Preserve the existing page structure, content, features, responsive behavior, and working interactions. Make focused changes to spacing, alignment, hierarchy, typography, contrast, and component styling only where the findings support them. Do not invent new business facts or remove existing features.",
    error_message,
  };
}

export function createVisualIterationScreenshot(browserReport) {
  if (!browserReport || typeof browserReport.screenshot_base64 !== "string" || browserReport.screenshot_base64.length < 16) return null;
  return {
    screenshot_base64: browserReport.screenshot_base64,
    mime_type: "image/jpeg",
    viewport: "desktop",
  };
}

export function makeStaticPreview(files) {
  const entries = Object.entries(files || {});
  const entry = entries.find(([name]) => name === "index.html") || entries.find(([name]) => name.endsWith("/index.html"));
  if (!entry) return "";
  const [entryPath, entryHtml] = entry;
  const baseDir = entryPath.includes("/") ? entryPath.slice(0, entryPath.lastIndexOf("/") + 1) : "";
  const normalise = (path) => {
    const parts = [];
    path.replace(/\\/g, "/").split("/").forEach((part) => {
      if (!part || part === ".") return;
      if (part === "..") parts.pop(); else parts.push(part);
    });
    return parts.join("/");
  };
  const findLocalFile = (reference) => {
    const clean = (reference || "").split(/[?#]/)[0].replace(/^\.\//, "");
    if (!clean || /^(?:[a-z]+:|\/\/|data:|#)/i.test(clean)) return null;
    for (const candidate of [normalise(baseDir + clean), normalise(clean)]) {
      const match = entries.find(([name]) => normalise(name) === candidate);
      if (match) return match[1];
    }
    return null;
  };
  let html = entryHtml;
  const linkedStyles = [];
  html = html.replace(/<link\b([^>]*?)href=[\"']([^\"']+)[\"']([^>]*)>/gi, (tag, before, href, after) => {
    if (!/rel=[\"']?stylesheet/i.test(before + after)) return tag;
    const css = findLocalFile(href);
    if (css == null) return "";
    linkedStyles.push(css); return "";
  });
  const allStyles = linkedStyles.length ? linkedStyles : entries.filter(([name]) => name.endsWith(".css")).map(([, value]) => value);
  const policy = '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'unsafe-inline\'; style-src \'unsafe-inline\'; img-src data: blob:; font-src data:; connect-src \'none\'; frame-src \'none\'; object-src \'none\'; form-action \'none\'; base-uri https://zeroaxis-preview.invalid">';
  const styleTag = allStyles.length ? "<style>" + allStyles.join("\n").replace(/<\/style/gi, "<\\/style") + "</style>" : "";
  if (/<head\b[^>]*>/i.test(html)) html = html.replace(/<head\b[^>]*>/i, (head) => head + policy + PREVIEW_BASE + styleTag);
  else html = "<head>" + policy + PREVIEW_BASE + styleTag + "</head>" + html;
  html = html.replace(/<script\b([^>]*?)src=[\"']([^\"']+)[\"']([^>]*)>\s*<\/script>/gi, (tag, before, src, after) => {
    const code = findLocalFile(src);
    if (code == null || /type=[\"']module[\"']/i.test(before + after)) return "";
    return "<script>" + code.replace(/<\/script/gi, "<\\/script") + "</script>";
  });
  html = html.replace(/<script\b[^>]*src=[\"']https?:[^>]+>\s*<\/script>/gi, "");
  return html;
}


export function getStaticPreviewBlocker(files) {
  const entries = Object.entries(files || {});
  const entry = entries.find(([name]) => name === "index.html") || entries.find(([name]) => name.endsWith("/index.html"));
  if (!entry) {
    const packageEntry = entries.find(([name]) => /(^|\/)package\.json$/.test(name));
    if (packageEntry) return "This project uses a JavaScript framework. It does not need a static index.html preview here. Select Run live preview to install its dependencies, build it, and start the app in an isolated sandbox.";
    return "No index.html entry page was found. Add an HTML entry page or open the source files.";
  }
  const html = String(entry[1] || "").toLowerCase();
  if (html.includes('type="module"') || html.includes("type='module'")) {
    return "This project uses JavaScript modules (for example, Vite or React). The static HTML preview cannot execute module imports. Select Run live preview above to build and start the application in an isolated sandbox.";
  }
  return "";
}

export function analyzeProjectFiles(files) {
  const entries = Object.entries(files || {});
  const normalise = (value) => String(value || "").split(String.fromCharCode(92)).join("/").replace(/^[.][/]/, "");
  const names = new Set(entries.map(([name]) => normalise(name)));
  const findings = [];
  const htmlEntry = entries.find(([name]) => normalise(name) === "index.html")
    || entries.find(([name]) => normalise(name).endsWith("/index.html"));
  const packageEntry = entries.find(([name]) => /(^|\/)package[.]json$/.test(normalise(name)));
  let packageJson = null;

  if (packageEntry) {
    try {
      packageJson = JSON.parse(String(packageEntry[1] || ""));
      if (!packageJson || typeof packageJson !== "object" || Array.isArray(packageJson)) {
        throw new Error("package.json must contain a JSON object.");
      }
    } catch (error) {
      findings.push({
        severity: "error",
        title: "Invalid package.json",
        detail: error instanceof Error ? error.message : "The package manifest is not valid JSON.",
      });
    }
  }

  if (!htmlEntry && !packageEntry) {
    findings.push({
      severity: "warning",
      title: "No application entry file",
      detail: "No index.html or package.json was found. Add an HTML entry page or a framework project manifest.",
    });
  } else if (!htmlEntry && packageEntry) {
    findings.push({
      severity: "warning",
      title: "Framework project needs a live build",
      detail: "No static index.html was found. This project needs its framework build and runtime to be previewed.",
    });
  }

  if (htmlEntry) {
    const [entryPath, html] = htmlEntry;
    const normalizedEntry = normalise(entryPath);
    const base = normalizedEntry.includes("/")
      ? normalizedEntry.slice(0, normalizedEntry.lastIndexOf("/") + 1)
      : "";
    const refs = [
      ...Array.from(String(html || "").matchAll(/<link\b[^>]*href=["']([^"'#]+)["'][^>]*>/gi), (match) => match[1]),
      ...Array.from(String(html || "").matchAll(/<script\b[^>]*src=["']([^"'#]+)["'][^>]*>/gi), (match) => match[1]),
    ];
    for (const ref of refs) {
      if (/^(?:[a-z]+:|[/]{2}|data:|#)/i.test(ref)) {
        findings.push({ severity: "warning", title: "External asset not included", detail: "Preview isolation may block external asset: " + ref });
        continue;
      }
      const clean = normalise(ref.split(/[?#]/)[0]).replace(/^[.][/]/, "");
      const parts = [];
      (base + clean).split("/").forEach((part) => {
        if (!part || part === ".") return;
        if (part === "..") parts.pop(); else parts.push(part);
      });
      const resolved = parts.join("/");
      if (!names.has(resolved) && !names.has(clean)) {
        findings.push({ severity: "error", title: "Missing local asset", detail: 'The HTML references "' + ref + '", but that file is not in the project.' });
      }
    }
    if (/<script\b[^>]*type=["']module["']/i.test(String(html || ""))) {
      findings.push({ severity: "warning", title: "Module script needs a build runtime", detail: "The static preview does not execute JavaScript module imports or install dependencies." });
    }
    if (/<form\b/i.test(String(html || ""))) {
      findings.push({ severity: "warning", title: "Form submission is restricted", detail: "The isolated preview blocks form submissions and network connections. Test form behaviour in a deployed app." });
    }
  }

  const sourceFiles = entries.filter(([name]) => /[.](?:[cm]?[jt]sx?|vue|svelte)$/i.test(normalise(name)));
  const importPattern = /\b(?:import\s+(?:[^"'()]*?\s+from\s*)?|export\s+[^"']*?\s+from\s*|(?:require|import)\s*\(\s*)["']([^"']+)["']/g;
  const extensions = [".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".json", ".css", ".scss", ".sass", ".vue", ".svelte"];
  const resolveLocalImport = (sourcePath, specifier) => {
    let target;
    if (specifier.startsWith("@/") || specifier.startsWith("~/")) {
      target = "src/" + specifier.slice(2);
    } else if (specifier.startsWith(".")) {
      const normalizedSource = normalise(sourcePath);
      const dir = normalizedSource.includes("/")
        ? normalizedSource.slice(0, normalizedSource.lastIndexOf("/") + 1)
        : "";
      const stack = [];
      (dir + specifier).split("/").forEach((part) => {
        if (!part || part === ".") return;
        if (part === "..") stack.pop(); else stack.push(part);
      });
      target = stack.join("/");
    } else {
      return true;
    }
    const candidates = [target];
    if (!/[.][a-z0-9]+$/i.test(target)) {
      extensions.forEach((extension) => candidates.push(target + extension));
      extensions.forEach((extension) => candidates.push(target.replace(/[/]$/, "") + "/index" + extension));
    }
    return candidates.some((candidate) => names.has(normalise(candidate)));
  };

  const declaredDependencies = new Set([
    ...Object.keys(packageJson?.dependencies || {}),
    ...Object.keys(packageJson?.devDependencies || {}),
    ...Object.keys(packageJson?.peerDependencies || {}),
  ]);
  const builtinModules = new Set([
    "assert", "buffer", "crypto", "events", "fs", "http", "https", "os", "path",
    "process", "stream", "url", "util", "zlib",
  ]);
  const undeclared = new Set();
  for (const [name, content] of sourceFiles) {
    importPattern.lastIndex = 0;
    let match;
    while ((match = importPattern.exec(String(content || "")))) {
      const specifier = match[1];
      if (specifier.startsWith(".") || specifier.startsWith("@/") || specifier.startsWith("~/")) {
        if (!resolveLocalImport(name, specifier)) {
          findings.push({
            severity: "error",
            title: "Unresolved local import",
            detail: name + ' imports "' + specifier + '", but no matching project file was found.',
          });
        }
        continue;
      }
      if (specifier.startsWith("node:") || builtinModules.has(specifier)) continue;
      const packageName = specifier.startsWith("@")
        ? specifier.split("/").slice(0, 2).join("/")
        : specifier.split("/")[0];
      if (packageJson && packageName && !declaredDependencies.has(packageName)) undeclared.add(packageName);
    }
  }

  if (undeclared.size) {
    findings.push({
      severity: "warning",
      title: "Packages missing from package.json",
      detail: "These imported packages are not listed in dependencies or devDependencies: " + Array.from(undeclared).sort().join(", ") + ". Add them before running the build.",
    });
  }

  const routerFiles = sourceFiles
    .filter(([, content]) => /<(?:BrowserRouter|HashRouter|MemoryRouter|RouterProvider)\b/.test(String(content || "")))
    .map(([name]) => normalise(name));
  if (routerFiles.length > 1) {
    findings.push({
      severity: "warning",
      title: "Possible duplicate React routers",
      detail: "Router providers appear in multiple files: " + routerFiles.join(", ") + ". Check that the app is wrapped by only one top-level router; nested routers commonly crash React Router.",
    });
  }

  if (packageJson && !packageJson.scripts?.build) {
    findings.push({
      severity: "warning",
      title: "No build script configured",
      detail: "package.json has no scripts.build command. Add the framework's production build command before deploying.",
    });
  }

  for (const [name, content] of entries) {
    if (!String(content || "").trim()) findings.push({ severity: "warning", title: "Empty project file", detail: name + " is empty." });
  }

  if (!findings.length) {
    findings.push({
      severity: "good",
      title: "Preflight checks passed",
      detail: "No missing local imports, obvious router duplication, invalid package manifest, or missing HTML assets were detected. A real build and browser test are still required.",
    });
  }
  return {
    fileCount: entries.length,
    hasHtmlEntry: Boolean(htmlEntry),
    errorCount: findings.filter((item) => item.severity === "error").length,
    warningCount: findings.filter((item) => item.severity === "warning").length,
    findings,
  };
}

export default function AIWorkspace({ adminTesting = false } = {}) {
  const [prompt, setPrompt] = useState("");
  const [title, setTitle] = useState("");
  const [mode, setMode] = useState("multi_file");
  const generationEstimate = useMemo(() => estimateMultiFileGenerationCost(prompt), [prompt]);
  const [autonomousBuildMode, setAutonomousBuildMode] = useState(false);
  const [project, setProject] = useState(null);
  const [projects, setProjects] = useState([]);
  const [loading, setLoading] = useState(false);
  const [agentSteps, setAgentSteps] = useState([]);
  const [agentConversation, setAgentConversation] = useState([]);
  const [followupInstruction, setFollowupInstruction] = useState("");
  const [followupLoading, setFollowupLoading] = useState(false);
  const [opening, setOpening] = useState(false);
  const [creditBalance, setCreditBalance] = useState(null);
  const [walletUnlimited, setWalletUnlimited] = useState(false);
  const [paymentsEnabled, setPaymentsEnabled] = useState(false);
  const [topupOrderId, setTopupOrderId] = useState("");
  const [topupAmount, setTopupAmount] = useState("100");
  const [topupBusy, setTopupBusy] = useState(false);
  const [showCode, setShowCode] = useState(false);
  const [editedHtml, setEditedHtml] = useState("");
  const [files, setFiles] = useState({});
  const [activeFile, setActiveFile] = useState("");
  const [saving, setSaving] = useState(false);
  const [revisionInstruction, setRevisionInstruction] = useState("");
  const [revising, setRevising] = useState(false);
  const [repairInstruction, setRepairInstruction] = useState("Fix the errors while preserving the existing features.");
  const [errorMessage, setErrorMessage] = useState("");
  const [repairing, setRepairing] = useState(false);
  const [planning, setPlanning] = useState(false);
  const [planningMessage, setPlanningMessage] = useState("");
  const [projectPlan, setProjectPlan] = useState(null);
  const [previewVersion, setPreviewVersion] = useState(0);
  const [previewWidth, setPreviewWidth] = useState("100%");
  const [newFilePath, setNewFilePath] = useState("");
  const [visualInspecting, setVisualInspecting] = useState(false);
  const [visualReport, setVisualReport] = useState(null);
  const [visualRepairing, setVisualRepairing] = useState(false);
  const [visualIterationRunning, setVisualIterationRunning] = useState(false);
  const [sandboxEnabled, setSandboxEnabled] = useState(false);
  const [sandboxRunning, setSandboxRunning] = useState(false);
  const [sandboxResult, setSandboxResult] = useState(null);
  const [livePreviewUrl, setLivePreviewUrl] = useState("");
  const [backendPreviewStatus, setBackendPreviewStatus] = useState("not_detected");
  const [apiProxyStatus, setApiProxyStatus] = useState("not_needed");
  const [livePreviewLoading, setLivePreviewLoading] = useState(false);
  const [runtimeDiagnostics, setRuntimeDiagnostics] = useState(null);
  const [diagnosticsLoading, setDiagnosticsLoading] = useState(false);
  const [diagnosticsRepairing, setDiagnosticsRepairing] = useState(false);
  const [browserTestRunning, setBrowserTestRunning] = useState(false);
  const [browserTestReport, setBrowserTestReport] = useState(null);
  const [browserTestJob, setBrowserTestJob] = useState(null);
  const [autonomousJob, setAutonomousJob] = useState(null);
  const [autonomousJobBusy, setAutonomousJobBusy] = useState(false);
  const [autonomousAppliedJobId, setAutonomousAppliedJobId] = useState("");

  const updateAgentStep = (label, status, detail = "") => {
    setAgentSteps((current) => {
      const exists = current.some((step) => step.label === label);
      return exists
        ? current.map((step) => step.label === label ? { ...step, status, detail } : step)
        : [...current, { label, status, detail }];
    });
  };

  const previewDocument = useMemo(() => makeStaticPreview(files), [files]);
  const previewBlocker = useMemo(() => getStaticPreviewBlocker(files), [files]);
  const projectDiagnostics = useMemo(() => analyzeProjectFiles(files), [files]);

  const loadProjects = async () => {
    try {
      const [projectResponse, usageResponse, walletResponse] = await Promise.all([api.get("/ai/projects"), api.get("/ai/usage"), api.get("/ai/credits/wallet")]);
      setProjects(projectResponse.data);
      setCreditBalance(walletResponse.data.balance);
      setWalletUnlimited(Boolean(walletResponse.data.unlimited));
      setPaymentsEnabled(Boolean(walletResponse.data.payments_enabled));
      try {
        const sandboxResponse = await api.get("/ai/agent/sandbox-status");
        setSandboxEnabled(Boolean(sandboxResponse.data.enabled));
      } catch { setSandboxEnabled(false); }
    } catch { /* Keep the workspace usable if history is unavailable. */ }
  };

  const startCreditTopup = async () => {
    let paymentWindow = window.open("about:blank", "_blank");
    setTopupBusy(true);
    try {
      const { data } = await api.post("/ai/credits/topup/create", { amount_inr: Number(topupAmount) });
      setTopupOrderId(data.order_id);
      if (paymentWindow) { paymentWindow.opener = null; paymentWindow.location.href = data.payment_url; }
      else window.location.assign(data.payment_url);
      toast.success("Checkout opened. Complete payment, then verify it here.");
    } catch (error) {
      paymentWindow?.close();
      toast.error(formatApiErrorDetail(error.response?.data?.detail) || "Could not start credit top-up.");
    } finally { setTopupBusy(false); }
  };

  const verifyCreditTopup = async () => {
    if (!topupOrderId) return;
    setTopupBusy(true);
    try {
      const { data } = await api.get(`/ai/credits/topup/${encodeURIComponent(topupOrderId)}/status`);
      if (data.status === "success") {
        toast.success(`₹${Number(data.credits_added || 0).toFixed(2)} added to your wallet.`);
        setTopupOrderId("");
        await loadProjects();
      } else if (data.status === "failed") {
        toast.error("The payment was not completed.");
      } else {
        toast.info("Payment is still pending. Try verification again shortly.");
      }
    } catch (error) {
      toast.error(formatApiErrorDetail(error.response?.data?.detail) || "Could not verify payment.");
    } finally { setTopupBusy(false); }
  };

  useEffect(() => { loadProjects(); }, []);

  useEffect(() => {
    // A generation job belongs to the server, not this page. Keep its ID locally
    // so reopening ZEROAXIS can reconnect to the same job instead of starting over.
    let jobId = "";
    try { jobId = window.localStorage.getItem("zeroaxis.activeGenerationJobId") || ""; } catch { /* Storage may be unavailable. */ }
    if (!jobId) return undefined;
    let stopped = false;
    let timer;
    setLoading(true);
    setAgentSteps([
      { label: "Reconnecting to generation", status: "running", detail: "Restoring the generation job that was already submitted." },
      { label: "Generating project files", status: "running", detail: "Checking the server-side job status." },
    ]);
    const poll = async () => {
      try {
        const { data } = await api.get(`/ai/agent/generate/${encodeURIComponent(jobId)}`);
        if (stopped) return;
        if (data.status === "completed" && data.project) {
          const restored = { ...data.project, project_type: "multi_file" };
          setProject(restored);
          setFiles(data.project.files || {});
          setActiveFile(Object.keys(data.project.files || {}).sort()[0] || "");
          setAgentSteps([
            { label: "Reconnecting to generation", status: "complete", detail: "Reconnected to your saved job." },
            { label: "Generating project files", status: "complete", detail: `${Object.keys(data.project.files || {}).length} files are ready.` },
            { label: "Saving the project", status: "complete", detail: "Your project is saved to your account." },
            { label: "Ready for preview", status: "complete", detail: "Your generated project has been restored." },
          ]);
          try { window.localStorage.removeItem("zeroaxis.activeGenerationJobId"); } catch { /* Ignore storage errors. */ }
          setLoading(false);
          await loadProjects();
          toast.success("Your previous generation has finished and was restored.");
          return;
        }
        if (data.status === "failed" || data.status === "cancelled") {
          try { window.localStorage.removeItem("zeroaxis.activeGenerationJobId"); } catch { /* Ignore storage errors. */ }
          setErrorMessage(data.message || "The previous generation did not complete.");
          setAgentSteps([{ label: "Generation stopped", status: "failed", detail: data.message || "The previous generation did not complete." }]);
          setLoading(false);
          return;
        }
        setAgentSteps([
          { label: "Reconnecting to generation", status: "complete", detail: "Reconnected to the server-side job." },
          { label: "Generating project files", status: "running", detail: data.message || "The server is still processing your project." },
        ]);
      } catch (error) {
        if (stopped) return;
        // A temporary network error must not erase the job ID. Retry when the
        // browser is online again or the workspace is reopened.
        setAgentSteps([{ label: "Reconnecting to generation", status: "running", detail: "Connection interrupted. Retrying the saved job…" }]);
      }
      if (!stopped) timer = window.setTimeout(poll, 3000);
    };
    poll();
    return () => { stopped = true; window.clearTimeout(timer); };
  }, []);

  const autonomousJobId = autonomousJob?.job_id;
  const autonomousJobStatus = autonomousJob?.status;

  useEffect(() => {
    const active = ["queued", "running"].includes(autonomousJobStatus);
    if (!project?.id || !active || !autonomousJobId) return undefined;
    let stopped = false;
    let timer;
    const poll = async () => {
      try {
        const { data } = await api.get("/ai/autonomous-repair-jobs/" + autonomousJobId);
        if (stopped) return;
        setAutonomousJob(data);
        if (["completed", "needs_manual_review", "failed", "cancelled"].includes(data.status)
            && data.result?.files_saved && autonomousAppliedJobId !== data.job_id) {
          setAutonomousAppliedJobId(data.job_id);
          const { data: saved } = await api.get("/ai/projects/" + project.id + "/files");
          if (!stopped) {
            setProject({ ...saved, project_type: "multi_file" });
            setFiles(saved.files || {});
            setActiveFile(Object.keys(saved.files || {}).sort()[0] || "");
            setLivePreviewUrl(data.result.preview_url || "");
          }
          await loadProjects();
        }
      } catch { /* Retry on the next poll; the job remains persisted server-side. */ }
      if (!stopped) timer = window.setTimeout(poll, 2500);
    };
    timer = window.setTimeout(poll, 500);
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [project?.id, autonomousJobId, autonomousJobStatus, autonomousAppliedJobId]);



  const waitForAgentPlan = async (requestPrompt) => {
    setPlanning(true);
    try {
      const { data: queued } = await api.post("/ai/agent/plan", { prompt: requestPrompt });
      if (queued.credit_balance != null) setCreditBalance(queued.credit_balance);
      setPlanningMessage(queued.message || "Your plan is queued.");
      const deadline = Date.now() + 4 * 60 * 1000;
      let consecutivePollErrors = 0;
      while (Date.now() < deadline) {
        await new Promise((resolve) => window.setTimeout(resolve, 1500));
        let status;
        try {
          const response = await api.get(`/ai/agent/plan/${queued.job_id}`);
          status = response.data;
          consecutivePollErrors = 0;
        } catch (pollError) {
          consecutivePollErrors += 1;
          setPlanningMessage("Reconnecting to the planning job…");
          if (consecutivePollErrors >= 5) throw pollError;
          continue;
        }
        setPlanningMessage(status.message || "The AI is preparing your plan.");
        if (status.status === "completed" && status.plan) return status.plan;
        if (status.status === "failed") throw new Error(status.message || "The AI could not prepare this plan.");
      }
      throw new Error("Planning is taking longer than expected. Your job remains saved; please retry shortly.");
    } finally {
      setPlanning(false);
    }
  };

  const planProject = async () => {
    if (prompt.trim().length < 30) {
      toast.error("Describe your project in at least 30 characters before planning.");
      return;
    }
    setPlanning(true);
    setPlanningMessage("Submitting your planning request…");
    setProjectPlan(null);
    try {
      const plan = await waitForAgentPlan(prompt.trim());
      setProjectPlan(plan);
      setPlanningMessage("");
      toast.success("Your implementation plan is ready.");
    } catch (error) {
      toast.error(formatApiErrorDetail(error.response?.data?.detail) || error.message || "Could not create a project plan.");
    } finally { setPlanning(false); }
  };

  const generate = async (event) => {
    event.preventDefault();
    const minimum = mode === "multi_file" ? 30 : 20;
    if (prompt.trim().length < minimum) {
      toast.error(`Describe your project in at least ${minimum} characters.`);
      return;
    }
    let requestText = prompt.trim();
    const runAutonomously = autonomousBuildMode && mode === "multi_file";
    setLoading(true);
    setProject(null);
    setFiles({});
    setSandboxResult(null);
    setLivePreviewUrl("");
    setAgentConversation([{ role: "user", content: requestText }, { role: "assistant", content: "I’ll create the project and show each stage. Then you can run the isolated production build and preview, with one automatic repair attempt if the build fails." }]);
    setAgentSteps([
      { label: "Understanding your request", status: "complete", detail: "Your instructions have been received." },
      { label: "Generating project files", status: "running", detail: "The AI provider is creating the project." },
      { label: "Saving the project", status: "pending", detail: "Waiting for generated files." },
      { label: "Running isolated checks", status: "pending", detail: "Waiting for generation to finish." },
      { label: "Repairing detected issues", status: "pending", detail: "Only used if checks report errors." },
      { label: "Ready for preview", status: "pending", detail: "Waiting for the build workflow." },
    ]);
    try {
      if (mode === "multi_file") {
        if (runAutonomously) {
          updateAgentStep("Planning implementation", "running", "Creating a structured plan before generating the project.");
          setPlanningMessage("Submitting the implementation plan…");
          const plannedPlan = await waitForAgentPlan(requestText);
          setProjectPlan(plannedPlan);
          const planContext = [plannedPlan.summary, ...(plannedPlan.steps || []).map((step) => `${step.title}: ${step.description}. Validation: ${step.validation || "Check the completed implementation."}`)].join("\n").slice(0, 3200);
          requestText = `${requestText}\n\nImplementation plan to follow:\n${planContext}`.slice(0, 7900);
          setPlanningMessage("");
          updateAgentStep("Planning implementation", "complete", `${plannedPlan.steps?.length || 0} implementation steps prepared.`);
        }
        const { data: queued } = await api.post("/ai/agent/generate", { prompt: requestText, title: title.trim() || undefined });
        if (queued.credit_balance != null) setCreditBalance(queued.credit_balance);
        try { window.localStorage.setItem("zeroaxis.activeGenerationJobId", queued.job_id); } catch { /* Server-side generation continues even if local storage is unavailable. */ }
        updateAgentStep("Generating project files", "running", "Generation is running in the background. You can leave this page and reconnect later.");
        let result = null;
        let resumedCheckpointJob = false;
        const deadline = Date.now() + 15 * 60 * 1000;
        while (Date.now() < deadline) {
          await new Promise((resolve) => window.setTimeout(resolve, 2500));
          const { data: status } = await api.get(`/ai/agent/generate/${queued.job_id}`);
          if (status.status === "failed") {
            if (status.can_retry && !resumedCheckpointJob) {
              resumedCheckpointJob = true;
              updateAgentStep(
                "Generating project files",
                "running",
                `A generation attempt failed. Resuming from ${status.completed_files} saved files.`
              );
              const { data: resumed } = await api.post(`/ai/agent/generate/${queued.job_id}/retry`);
              if (resumed.credit_balance != null) setCreditBalance(resumed.credit_balance);
              continue;
            }
            throw new Error(status.message || "The AI could not complete this project.");
          }
          if (status.status === "completed" && status.project) {
            result = status;
            break;
          }
          if (status.stage === "saving") {
            updateAgentStep("Generating project files", "complete", "The AI returned the project files.");
            updateAgentStep("Saving the project", "running", status.message || "Saving your project.");
          } else {
            updateAgentStep("Generating project files", "running", status.message || "The AI provider is creating the project.");
          }
        }
        if (!result) throw new Error("This generation is taking longer than expected. Your job may still be running; please reopen the workspace and check again shortly.");
        try { window.localStorage.removeItem("zeroaxis.activeGenerationJobId"); } catch { /* Ignore storage errors. */ }
        const data = { project: result.project };
        const generatedProject = { ...data.project, project_type: "multi_file" };
        setProject(generatedProject);
        setFiles(data.project.files || {});
        setActiveFile(Object.keys(data.project.files || {})[0] || "");
        updateAgentStep("Generating project files", "complete", `${Object.keys(data.project.files || {}).length} project files were generated.`);
        updateAgentStep("Saving the project", "complete", "The project has been saved to your account.");
        if (runAutonomously) {
          updateAgentStep("Running isolated checks", "running", "Starting the isolated build and live preview.");
          const previewResult = await createLivePreview(generatedProject, data.project.files || {});
          if (previewResult?.preview_url) {
            const browserResult = previewResult.browser_test || null;
            if (browserResult && browserResult.status !== "passed") {
              updateAgentStep("Repairing detected issues", "running", "Browser checks found issues. Queueing bounded autonomous repair.");
              await runAutonomousRepair(generatedProject, data.project.files || {});
            } else if (browserResult?.status === "passed") {
              updateAgentStep("Running browser checks", "complete", "Browser smoke tests passed.");
              updateAgentStep("Repairing detected issues", "skipped", "No repair was needed.");
            } else {
              updateAgentStep("Running browser checks", "warning", "Browser checks could not be completed. Review the report and run them manually when available.");
              updateAgentStep("Repairing detected issues", "skipped", "Repair was not started without a browser-test report.");
            }
          } else {
            updateAgentStep("Running isolated checks", "failed", "The preview could not be started. Review the build report and retry.");
            updateAgentStep("Repairing detected issues", "skipped", "Automatic repair was not started because no preview was available.");
          }
          updateAgentStep("Ready for preview", "complete", "Autonomous build workflow finished. Review the validation report and preview.");
        } else {
          updateAgentStep("Running isolated checks", "skipped", "Use Run live preview to build and validate this project.");
          updateAgentStep("Repairing detected issues", "skipped", "Enable Autonomous build mode to run browser checks and bounded repair automatically.");
          updateAgentStep("Ready for preview", "complete", "Your project is ready. Start a live preview when you want to run it.");
        }
        setAgentConversation((current) => [...current, {
          role: "assistant",
          content: "The project generation workflow has finished. Open the activity steps above to see what passed, what was repaired, and what still needs verification.",
        }]);
        toast.success("Your multi-file project workflow has finished.");
      } else {
        const { data } = await api.post("/ai/generate", { prompt: requestText, title: title.trim() || undefined });
        if (data.credit_balance != null) setCreditBalance(data.credit_balance);
        setProject({ ...data.project, project_type: "html" });
        setEditedHtml(data.project.html || "");
        updateAgentStep("Generating project files", "complete", "The website HTML was generated.");
        updateAgentStep("Saving the project", "complete", "The website has been saved to your account.");
        updateAgentStep("Running isolated checks", "skipped", "The isolated source checker is available for multi-file projects.");
        updateAgentStep("Repairing detected issues", "skipped", "No isolated-check failure was available.");
        updateAgentStep("Ready for preview", "complete", "Your website is ready to preview.");
        setAgentConversation((current) => [...current, { role: "assistant", content: "Your website is ready. You can preview it, view the code, or ask for changes using the AI revision panel." }]);
        toast.success("Your website has been generated.");
      }
      await loadProjects();
    } catch (error) {
      await loadProjects();
      const message = formatApiErrorDetail(error.response?.data?.detail) || error.message || "Generation failed.";
      updateAgentStep("Generating project files", "failed", message);
      setAgentConversation((current) => [...current, { role: "assistant", content: `I couldn't finish this request: ${message}` }]);
      toast.error(message);
    } finally { setLoading(false); }
  };

  const sendProjectMessage = async (event) => {
    event.preventDefault();
    const instruction = followupInstruction.trim();
    if (!project || project.project_type !== "multi_file" || instruction.length < 10 || followupLoading) return;
    setFollowupLoading(true);
    setFollowupInstruction("");
    setAgentConversation((current) => [...current, { role: "user", content: instruction }]);
    setAgentSteps([
      { label: "Understanding your follow-up", status: "complete", detail: "Your change request has been received." },
      { label: "Updating existing project files", status: "running", detail: "The AI is modifying the current project while preserving unrelated features." },
      { label: "Saving updated files", status: "pending", detail: "Waiting for the revised file map." },
      { label: "Build verification", status: "pending", detail: "Run a live preview to install dependencies and verify the production build." },
    ]);
    try {
      const response = await api.post("/ai/projects/" + project.id + "/revise-files", { instruction });
      updateAgentStep("Updating existing project files", "complete", String(response.data.file_count || Object.keys(response.data.files || {}).length) + " files returned by the AI.");
      updateAgentStep("Saving updated files", "running", "Validating and saving the revised project.");
      const saved = await api.put("/ai/projects/" + project.id + "/files", { files: response.data.files || {} });
      const nextFiles = saved.data.files || response.data.files || {};
      setFiles(nextFiles);
      setActiveFile(Object.keys(nextFiles).sort()[0] || "");
      setLivePreviewUrl("");
      setSandboxResult(null);
      updateAgentStep("Saving updated files", "complete", "The revised files are saved to your project.");
      updateAgentStep("Build verification", "pending", "No build has been run yet. Start a live preview to verify it.");
      setAgentConversation((current) => [...current, { role: "assistant", content: "I’ve updated and saved the existing project. The previous preview was cleared because the source changed. Run a live preview to install dependencies and check the production build." }]);
      await loadProjects();
      toast.success("Project updated.");
    } catch (error) {
      const message = formatApiErrorDetail(error.response?.data?.detail) || "The AI could not update this project.";
      updateAgentStep("Updating existing project files", "failed", message);
      updateAgentStep("Saving updated files", "skipped", "No new files were saved.");
      updateAgentStep("Build verification", "skipped", "The revision did not complete.");
      setAgentConversation((current) => [...current, { role: "assistant", content: "I couldn't apply that change: " + message }]);
      setFollowupInstruction(instruction);
      toast.error(message);
    } finally { setFollowupLoading(false); }
  };

  const openProject = async (id, projectType = "html") => {
    setOpening(true);
    setSandboxResult(null);
    setLivePreviewUrl("");
    try {
      if (projectType === "multi_file") {
        const { data } = await api.get(`/ai/projects/${id}/files`);
        setProject({ ...data, project_type: "multi_file", prompt: "" });
        setFiles(data.files || {});
        setAutonomousJob(null);
        setAutonomousAppliedJobId("");
        try {
          const { data: latest } = await api.get(`/ai/projects/${id}/autonomous-repair-jobs/latest`);
          setAutonomousJob(latest.job || null);
        } catch { /* Project remains available if job history cannot be loaded. */ }
        setActiveFile(Object.keys(data.files || {})[0] || "");
        setEditedHtml("");
      } else {
        const { data } = await api.get(`/ai/projects/${id}`);
        setProject({ ...data, project_type: "html" });
        setEditedHtml(data.html || "");
        setFiles({});
        setPrompt(data.prompt || "");
        setTitle(data.title || "");
      }
      setShowCode(false);
      setAgentConversation([{ role: "assistant", content: "This saved project is open. Send a message below to request changes, or run a live preview to build and test it." }]);
      setAgentSteps([{ label: "Project loaded", status: "complete", detail: "Your saved project files are ready to edit." }]);
    } catch (error) {
      toast.error(formatApiErrorDetail(error.response?.data?.detail) || "Could not open project.");
    } finally { setOpening(false); }
  };

  const saveChanges = async () => {
    if (!project?.id) return;
    setSaving(true);
    try {
      if (project.project_type === "multi_file") {
        const { data } = await api.put(`/ai/projects/${project.id}/files`, { files });
        setFiles(data.files || files);
      } else {
        const { data } = await api.put(`/ai/projects/${project.id}`, {
          title: (title.trim() || project.title || "Untitled website"), html: editedHtml,
        });
        setProject({ ...data, project_type: "html" });
        setEditedHtml(data.html || "");
        setTitle(data.title);
      }
      setLivePreviewUrl("");
      setBrowserTestReport(null);
      await loadProjects();
      toast.success("Your changes have been saved. Run a new live preview to verify them.");
    } catch (error) {
      toast.error(formatApiErrorDetail(error.response?.data?.detail) || "Could not save your changes.");
    } finally { setSaving(false); }
  };

  const reviseWithAI = async () => {
    if (!project?.id || project.project_type !== "html" || revisionInstruction.trim().length < 10) {
      toast.error("AI revision is currently available for HTML projects. Describe at least 10 characters.");
      return;
    }
    setRevising(true);
    try {
      const { data } = await api.post(`/ai/projects/${project.id}/revise`, { instruction: revisionInstruction.trim() });
      setProject({ ...data.project, project_type: "html" });
      setEditedHtml(data.project.html);
      setRevisionInstruction("");
      await loadProjects();
      toast.success("Your website has been updated.");
    } catch (error) {
      toast.error(formatApiErrorDetail(error.response?.data?.detail) || "AI revision failed.");
    } finally { setRevising(false); }
  };

  const downloadProject = async () => {
    if (!project?.id) return;
    try {
      if (project.project_type === "multi_file") {
        const response = await api.get(`/ai/projects/${project.id}/download`, { responseType: "blob" });
        const url = URL.createObjectURL(response.data);
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = `${(project.title || "zeroaxis-project").toLowerCase().replace(/[^a-z0-9]+/g, "-")}.zip`;
        document.body.appendChild(anchor); anchor.click(); anchor.remove(); URL.revokeObjectURL(url);
      } else {
        const blob = new Blob([editedHtml || project.html], { type: "text/html;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const anchor = document.createElement("a"); anchor.href = url;
        anchor.download = `${(project.title || "zeroaxis-website").toLowerCase().replace(/[^a-z0-9]+/g, "-")}.html`;
        document.body.appendChild(anchor); anchor.click(); anchor.remove(); URL.revokeObjectURL(url);
      }
    } catch (error) {
      toast.error(formatApiErrorDetail(error.response?.data?.detail) || "Download failed.");
    }
  };

  const updateActiveFile = (value) => setFiles((current) => ({ ...current, [activeFile]: value }));
  const addProjectFile = () => {
    const path = newFilePath.trim().replace(/\\/g, "/");
    const parts = path.split("/");
    const allowed = /\.(html|css|js|jsx|ts|tsx|json|md|svg|txt|py|toml|ya?ml|xml|ini|cfg|go|java|kt|swift|rs|c|h|cpp|hpp|cs|php|rb|sql|mod|gradle|properties)$/i;
    if (!path || path.startsWith("/") || /^[A-Za-z]:/.test(path) || parts.some((part) => !part || part === "." || part === "..") || !allowed.test(path)) {
      toast.error("Enter a safe relative file path with a supported extension.");
      return;
    }
    if (Object.prototype.hasOwnProperty.call(files, path)) {
      toast.error("That file already exists.");
      return;
    }
    if (Object.keys(files).length >= 30) {
      toast.error("A project can contain up to 30 files.");
      return;
    }
    setFiles((current) => ({ ...current, [path]: "" }));
    setActiveFile(path);
    setNewFilePath("");
  };

  const removeActiveFile = () => {
    if (!activeFile) return;
    if (activeFile === "index.html" || activeFile.endsWith("/index.html")) {
      toast.error("Keep the HTML entry file so the project remains previewable.");
      return;
    }
    const remainingFiles = { ...files };
    delete remainingFiles[activeFile];
    setFiles(remainingFiles);
    setActiveFile(Object.keys(remainingFiles).sort()[0] || "");
  };


  const runSandboxChecks = async () => {
    if (!project?.id || project.project_type !== "multi_file") return;
    setSandboxRunning(true);
    setSandboxResult(null);
    try {
      const { data } = await api.post(`/ai/projects/${project.id}/sandbox-check`);
      let parsedOutput = null;
      try { parsedOutput = JSON.parse(data.result?.output || ""); } catch { /* Keep raw output for diagnostics. */ }
      setSandboxResult({ ...data.result, parsedOutput });
      if (data.result?.status === "passed") toast.success("Isolated source checks passed.");
      else toast.error("Isolated source checks found a problem.");
    } catch (error) {
      toast.error(formatApiErrorDetail(error.response?.data?.detail) || "Isolated checks could not run.");
    } finally { setSandboxRunning(false); }
  };

  const createLivePreview = async (projectOverride = project, filesOverride = files) => {
    if (!projectOverride?.id || projectOverride.project_type !== "multi_file" || livePreviewLoading) return null;
    setLivePreviewLoading(true);
    setLivePreviewUrl("");
    setRuntimeDiagnostics(null);
    setBackendPreviewStatus("not_detected");
    setApiProxyStatus("not_needed");
    setAgentSteps([
      { label: "Saving current files", status: "running", detail: "Saving the latest editor changes." },
      { label: "Installing dependencies", status: "pending", detail: "Preparing the isolated preview environment." },
      { label: "Running production build", status: "pending", detail: "Checking the framework build when a build script exists." },
      { label: "Starting live preview", status: "pending", detail: "Waiting for the app server to become ready." },
      { label: "Running browser checks", status: "pending", detail: "Checking the running app for runtime errors, broken navigation and mobile overflow." },
      { label: "Automatic repair", status: "pending", detail: "Only used if the production build fails or autonomous build mode requests a repair." },
    ]);
    try {
      await api.put("/ai/projects/" + projectOverride.id + "/files", { files: filesOverride });
      updateAgentStep("Saving current files", "complete", "Latest source files are saved.");
      updateAgentStep("Installing dependencies", "running", "Daytona is preparing the isolated environment.");
      updateAgentStep("Running production build", "running", "Installing packages and running npm run build when configured.");
      let data;
      try {
        const response = await api.post("/ai/projects/" + projectOverride.id + "/preview");
        data = response.data;
        updateAgentStep("Installing dependencies", "complete", "Project dependencies were installed.");
        updateAgentStep("Running production build", "complete", data.build_status === "passed" ? "Production build passed." : data.build_status === "no_build_script" ? "No build script is defined; source was prepared for preview." : "No framework build was required.");
        updateAgentStep("Starting live preview", "complete", "The preview server is ready.");
        updateAgentStep("Automatic repair", "skipped", "The build succeeded; no repair was needed.");
      } catch (previewError) {
        const buildError = formatApiErrorDetail(previewError.response?.data?.detail) || "The isolated build or preview failed.";
        if (previewError.response?.status !== 409) throw previewError;
        updateAgentStep("Running production build", "failed", buildError);
        updateAgentStep("Automatic repair", "running", "The AI is reviewing the build error and preparing a focused repair.");
        const repairResponse = await api.post("/ai/projects/" + projectOverride.id + "/repair", {
          instruction: "Fix the reported production build or preview startup error. Preserve the existing design, routes, content, features, framework, and working interactions. Make the smallest necessary source changes and return the complete project.",
          error_message: buildError.slice(0, 7800),
        });
        const repairedFiles = repairResponse.data.files || {};
        const savedRepair = await api.put("/ai/projects/" + projectOverride.id + "/files", { files: repairedFiles });
        const nextFiles = savedRepair.data.files || repairedFiles;
        setFiles(nextFiles);
        setActiveFile(Object.keys(nextFiles).sort()[0] || "");
        updateAgentStep("Automatic repair", "complete", "The AI repair was saved. Retrying the isolated build once.");
        updateAgentStep("Installing dependencies", "running", "Preparing the repaired project.");
        updateAgentStep("Running production build", "running", "Verifying the repaired source with a second preview attempt.");
        const retry = await api.post("/ai/projects/" + projectOverride.id + "/preview");
        data = retry.data;
        updateAgentStep("Installing dependencies", "complete", "Dependencies were installed for the repaired project.");
        updateAgentStep("Running production build", "complete", data.build_status === "passed" ? "The repaired production build passed." : "The repaired project has no build script; preview startup succeeded.");
        updateAgentStep("Starting live preview", "complete", "The repaired app preview is ready.");
        setAgentConversation((current) => [...current, { role: "assistant", content: "The first build failed. I applied one focused repair, saved the updated files, and the retry succeeded. The live preview is ready." }]);
      }
      setBackendPreviewStatus(data.backend_status || "not_detected");
      setApiProxyStatus(data.api_proxy_status || "not_needed");
      setLivePreviewUrl(data.preview_url || "");
      await loadProjects();
      let browserResult = null;
      if (data.preview_url) {
        updateAgentStep("Running browser checks", "running", "Running Playwright Chromium checks against the isolated preview.");
        browserResult = await runBrowserSmokeTest(projectOverride, data.preview_url);
        if (browserResult?.status === "passed") {
          updateAgentStep("Running browser checks", "complete", "Visible page content rendered with no uncaught errors or mobile horizontal overflow.");
        } else if (browserResult) {
          const reason = browserResult.failure_reason
            || `Browser checks found ${(browserResult.page_errors || []).length + (browserResult.console_errors || []).length} page/console errors.`;
          updateAgentStep("Running browser checks", "warning", reason);
        } else {
          updateAgentStep("Running browser checks", "warning", "The preview started, but the automatic browser check could not complete. You can retry it from the preview tools.");
        }
      } else {
        updateAgentStep("Running browser checks", "skipped", "No preview URL was returned.");
      }
      if (browserResult?.status === "failed") {
        toast.error(browserResult.failure_reason || "The preview started, but browser checks found issues. Review the browser report.");
      } else if (!browserResult) {
        toast.info("The preview started, but automatic browser checks could not complete. Review the preview and retry the test.");
      } else if (browserResult.status === "running" || browserResult.status === "queued") {
        toast.info("The preview is ready; Chromium is still checking it in the background.");
      } else {
        toast.success(data.api_proxy_status === "enabled" ? "Preview is ready; frontend and backend are connected through /api." : "Live preview and browser checks are ready.");
      }
      return { ...data, browser_test: browserResult };
    } catch (error) {
      const message = formatApiErrorDetail(error.response?.data?.detail) || "Could not build or start the live preview.";
      updateAgentStep("Starting live preview", "failed", message);
      setAgentConversation((current) => [...current, { role: "assistant", content: "I couldn't complete the build/preview workflow: " + message }]);
      toast.error(message);
      return null;
    } finally { setLivePreviewLoading(false); }
  };


  const checkRuntimeDiagnostics = async () => {
    if (!project?.id || !livePreviewUrl || diagnosticsLoading) return;
    setDiagnosticsLoading(true);
    try {
      const { data } = await api.get(`/ai/projects/${project.id}/diagnostics`);
      setRuntimeDiagnostics(data);
      toast.success(data.health === "healthy" ? "Runtime checks passed." : "Runtime issues detected. Review the process logs.");
    } catch (error) {
      const message = formatApiErrorDetail(error.response?.data?.detail) || "Could not read runtime diagnostics.";
      toast.error(message);
    } finally { setDiagnosticsLoading(false); }
  };


  const runAutonomousRepair = async (projectOverride = project, filesOverride = files) => {
    if (!projectOverride?.id || projectOverride.project_type !== "multi_file" || autonomousJobBusy) return;
    setAutonomousJobBusy(true);
    setAutonomousJob(null);
    setAutonomousAppliedJobId("");
    try {
      await api.put("/ai/projects/" + projectOverride.id + "/files", { files: filesOverride });
      const { data: queued } = await api.post("/ai/projects/" + projectOverride.id + "/autonomous-repair");
      setAutonomousJob({ job_id: queued.job_id, project_id: projectOverride.id, status: "queued", stage: "queued", message: queued.message, repair_attempts: 0 });
      toast.success("Autonomous repair queued. Progress will continue updating if you navigate away and return.");
    } catch (error) {
      toast.error(formatApiErrorDetail(error.response?.data?.detail) || "Could not start autonomous repair.");
    } finally { setAutonomousJobBusy(false); }
  };

  const cancelAutonomousRepair = async () => {
    if (!autonomousJob?.job_id) return;
    try {
      const { data } = await api.post("/ai/autonomous-repair-jobs/" + autonomousJobId + "/cancel");
      setAutonomousJob((current) => ({ ...current, status: data.status === "cancelled" ? "cancelled" : "running", cancel_requested: true, message: data.status === "cancelled" ? "Cancelled." : "Cancellation requested; waiting for a safe checkpoint." }));
      toast.info(data.status === "cancelled" ? "Repair cancelled." : "Cancellation requested.");
    } catch (error) {
      toast.error(formatApiErrorDetail(error.response?.data?.detail) || "Could not cancel this repair.");
    }
  };

  const runBrowserSmokeTest = async (projectOverride = project, previewUrl = livePreviewUrl) => {
    if (!projectOverride?.id || !previewUrl || browserTestRunning) return null;
    setBrowserTestRunning(true);
    setBrowserTestReport(null);
    try {
      let data;
      let job = browserTestJob?.projectId === projectOverride.id ? browserTestJob : null;
      if (job) {
        data = { job_id: job.jobId, status: "running" };
      } else {
        const queued = await api.post(`/ai/projects/${projectOverride.id}/browser-test`);
        data = queued.data;
        if (data.job_id && ["queued", "running"].includes(data.status)) {
          job = { projectId: projectOverride.id, jobId: data.job_id };
          setBrowserTestJob(job);
        }
      }

      if (job) {
        const deadline = Date.now() + 8 * 60 * 1000;
        let firstPoll = true;
        while (Date.now() < deadline) {
          if (!firstPoll) await new Promise((resolve) => setTimeout(resolve, 2000));
          firstPoll = false;
          const status = await api.get(
            `/ai/projects/${projectOverride.id}/browser-test/${job.jobId}`
          );
          if (status.data.status === "completed" && status.data.report) {
            data = status.data.report;
            setBrowserTestJob(null);
            break;
          }
          if (status.data.status === "failed") {
            setBrowserTestJob(null);
            data = {
              status: "failed",
              failure_reason: status.data.failure_reason || "The browser test failed. Please retry.",
            };
            break;
          }
          setBrowserTestReport({
            status: status.data.status === "queued" ? "queued" : "running",
            failure_reason: "Chromium is starting in the preview sandbox. This can take a few minutes.",
          });
        }
        if (["queued", "running"].includes(data.status)) {
          const stillRunning = {
            status: data.status,
            failure_reason: "The test is still running. Click Run browser test again to retrieve the same result.",
          };
          setBrowserTestReport(stillRunning);
          toast.info(stillRunning.failure_reason);
          return stillRunning;
        }
      }

      setBrowserTestReport(data);
      if (data.status === "passed") {
        toast.success("Playwright browser smoke test passed.");
      } else {
        toast.error(data.failure_reason || "Browser test found issues. Review the report.");
      }
      return data;
    } catch (error) {
      if (error.response?.status === 404) setBrowserTestJob(null);
      const detail = error.response?.data?.detail;
      let message;
      if (detail) {
        message = formatApiErrorDetail(detail);
      } else if (error.response) {
        message = `Browser test request failed (HTTP ${error.response.status}).`;
      } else if (error.request) {
        message = "Browser test could not reach the API. Check the connection and retry.";
      } else {
        message = "Browser test could not start. Please try again.";
      }
      setBrowserTestReport({ status: "failed", failure_reason: message });
      toast.error(message);
      return null;
    } finally { setBrowserTestRunning(false); }
  };

  const repairFromRuntimeDiagnostics = async () => {
    if (!project?.id || !runtimeDiagnostics || diagnosticsRepairing) return;
    const error_message = JSON.stringify({
      health: runtimeDiagnostics.health,
      sandbox_state: runtimeDiagnostics.sandbox_state,
      issues: runtimeDiagnostics.issues,
      ports: runtimeDiagnostics.ports,
      processes: (runtimeDiagnostics.processes || []).map((item) => ({
        name: item.name, state: item.state, exit_code: item.exit_code,
        logs: String(item.logs || "").slice(-2500),
      })),
    }).slice(0, 7800);
    setDiagnosticsRepairing(true);
    try {
      const { data } = await api.post(`/ai/projects/${project.id}/repair`, {
        instruction: "Diagnose and fix the runtime startup or process errors shown in these diagnostics. Preserve the existing framework, architecture, design, routes, content, features and working interactions. Make the smallest necessary changes. Return the complete project file map.",
        error_message,
      });
      const proposed = data.files || {};
      setFiles(proposed);
      setActiveFile(Object.keys(proposed).sort()[0] || "");
      setShowCode(true);
      await loadProjects();
      toast.success("AI prepared a runtime repair proposal. Review it and save when ready.");
    } catch (error) {
      toast.error(formatApiErrorDetail(error.response?.data?.detail) || "AI runtime repair failed.");
    } finally { setDiagnosticsRepairing(false); }
  };

  const repairProject = async () => {
    if (!project?.id || project.project_type !== "multi_file" || errorMessage.trim().length < 5 || repairInstruction.trim().length < 10) {
      toast.error("Add the error message and a repair instruction.");
      return;
    }
    setRepairing(true);
    try {
      const { data } = await api.post(`/ai/projects/${project.id}/repair`, {
        instruction: repairInstruction.trim(),
        error_message: errorMessage.trim(),
      });
      setFiles(data.files || {});
      setActiveFile(Object.keys(data.files || {})[0] || "");
      setShowCode(true);
      setErrorMessage("");
      await loadProjects();
      toast.success("AI repair proposal generated. Review the files and save when ready.");
    } catch (error) {
      toast.error(formatApiErrorDetail(error.response?.data?.detail) || "AI repair failed.");
    } finally { setRepairing(false); }
  };

  const inspectScreenshot = async (event) => {
    const selected = Array.from(event.target.files || []);
    event.target.value = "";
    if (!selected.length || !project?.id || project.project_type !== "multi_file") return;
    if (selected.length > 3) { toast.error("Choose at most three screenshots: desktop, tablet and mobile."); return; }
    if (selected.some((file) => !["image/png", "image/jpeg", "image/webp"].includes(file.type) || file.size > 4 * 1024 * 1024)) {
      toast.error("Each screenshot must be PNG, JPEG or WebP and smaller than 4 MB."); return;
    }
    const readScreenshot = (file, index) => new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onerror = () => reject(new Error("Could not read one of the screenshot files."));
      reader.onload = () => {
        const dataUrl = String(reader.result || "");
        const screenshot_base64 = dataUrl.split(",")[1];
        if (!screenshot_base64) return reject(new Error("A screenshot could not be encoded."));
        const name = file.name.toLowerCase();
        const viewport = name.includes("mobile") ? "mobile" : name.includes("tablet") ? "tablet" : name.includes("desktop") ? "desktop" : ["desktop", "tablet", "mobile"][index];
        resolve({ screenshot_base64, mime_type: file.type, viewport });
      };
      reader.readAsDataURL(file);
    });
    setVisualInspecting(true);
    setVisualReport(null);
    try {
      const screenshots = await Promise.all(selected.map(readScreenshot));
      const response = await api.post("/ai/projects/" + project.id + "/visual-inspect-batch", { screenshots });
      setVisualReport(response.data.report);
      await loadProjects();
      toast.success("Visual inspection completed for " + response.data.reports.length + " viewport(s).");
    } catch (error) {
      toast.error(formatApiErrorDetail(error.response?.data?.detail) || error.message || "Visual inspection failed.");
    } finally { setVisualInspecting(false); }
  };

  const runVisualIteration = async () => {
    if (!project?.id || project.project_type !== "multi_file" || !livePreviewUrl || visualIterationRunning) return;
    setVisualIterationRunning(true);
    try {
      const browserReport = await runBrowserSmokeTest(project, livePreviewUrl);
      const screenshot = createVisualIterationScreenshot(browserReport);
      if (!screenshot) {
        toast.error("The browser test did not return a screenshot. Check the browser report and try again.");
        return;
      }
      const inspected = await api.post(`/ai/projects/${project.id}/visual-inspect`, screenshot);
      setVisualReport(inspected.data.report);
      const request = createVisualRepairRequest(inspected.data.report);
      if (!request) {
        toast.success("Visual inspection found no actionable design changes.");
        return;
      }
      const { data } = await api.post(`/ai/projects/${project.id}/repair`, request);
      const proposal = data.files || {};
      if (!Object.keys(proposal).length) throw new Error("The AI returned no revised project files.");
      setFiles(proposal);
      setActiveFile(Object.keys(proposal).sort()[0] || "");
      setShowCode(true);
      setAgentConversation((current) => [...current, {
        role: "assistant",
        content: "I inspected the live preview and prepared a visual improvement proposal. Review the changed files, then save and run a new live preview to verify the result. The original saved project was not overwritten.",
      }]);
      await loadProjects();
      toast.success("Visual improvement proposal ready. Review it before saving.");
    } catch (error) {
      toast.error(formatApiErrorDetail(error.response?.data?.detail) || error.message || "Visual iteration could not be completed.");
    } finally {
      setVisualIterationRunning(false);
    }
  };

  const repairFromVisualReport = async () => {
    if (!project?.id || project.project_type !== "multi_file" || !visualReport) return;
    const request = createVisualRepairRequest(visualReport);
    if (!request) {
      toast.error("The inspection found no visual issues that need a repair proposal.");
      return;
    }
    setVisualRepairing(true);
    try {
      const { data } = await api.post(`/ai/projects/${project.id}/repair`, request);
      setFiles(data.files || {});
      setActiveFile(Object.keys(data.files || {}).sort()[0] || "");
      setShowCode(true);
      await loadProjects();
      toast.success("Visual repair proposal generated. Review the files and save when ready.");
    } catch (error) {
      toast.error(formatApiErrorDetail(error.response?.data?.detail) || "Could not generate visual fixes.");
    } finally {
      setVisualRepairing(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#F8F9FA] text-[#0A1128]">
      <header className="h-16 bg-white border-b border-[#E5E7EB]">
        <div className="max-w-[1500px] mx-auto h-full px-4 md:px-8 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <Link to={adminTesting ? "/admin" : "/"} aria-label={adminTesting ? "Back to admin panel" : "Back to ZEROAXIS"} data-testid="ai-back-home" className="p-2 border border-[#E5E7EB] rounded-sm hover:bg-gray-50"><ArrowLeft size={17} /></Link>
            <div><div className="font-serif text-lg font-bold">ZEROAXIS <span className="text-[#00509E]">AI</span></div><div className="text-xs text-gray-500">{adminTesting ? "Admin testing workspace" : "AI project workspace"}</div></div>
          </div>
          <div className="text-xs text-gray-500 hidden sm:block">{adminTesting ? "Admin mode · ZEROAXIS AI daily quotas disabled" : "Up to 5 generations per day"}</div>
        </div>
      </header>

      <main className="max-w-[1500px] mx-auto p-4 md:p-8">
        <div className="mb-6">
          <p className="text-xs font-semibold tracking-[0.16em] text-[#00509E] uppercase mb-2">AI app and website builder</p>
          <h1 className="font-serif text-3xl md:text-4xl font-bold mb-2">Build beyond a single HTML page.</h1>
          <p className="text-gray-600 max-w-2xl">Generate a multi-file project, edit its source files, preview its static entry page, and export the complete project.</p>
        </div>

        {(agentSteps.length > 0 || project?.project_type === "multi_file") && (
          <section className="mb-5 grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_minmax(280px,0.85fr)] gap-4" aria-live="polite" data-testid="ai-agent-conversation">
            <div className="rounded-xl border border-[#E5E7EB] bg-white p-4 md:p-5 space-y-3">
              <div className="flex items-center justify-between gap-3">
                <div><h2 className="font-semibold text-sm">ZEROAXIS AI conversation</h2><p className="text-xs text-gray-500 mt-1">Your request and the agent’s latest response.</p></div>
                <span className="text-[11px] rounded-full bg-blue-50 text-[#00509E] px-2 py-1">{loading ? "Working" : "Run summary"}</span>
              </div>
              <div className="space-y-3 max-h-56 overflow-y-auto">
                {agentConversation.map((message, index) => (
                  <div key={index} className={`flex ${message.role === "user" ? "justify-end" : "justify-start"}`}>
                    <div className={`max-w-[92%] rounded-xl px-3 py-2 text-sm whitespace-pre-wrap ${message.role === "user" ? "bg-[#00509E] text-white" : "bg-[#F3F5F8] text-[#182033]"}`}>
                      <div className="text-[10px] font-semibold uppercase tracking-wide opacity-70 mb-1">{message.role === "user" ? "You" : "ZEROAXIS AI"}</div>
                      {message.content}
                    </div>
                  </div>
                ))}
              </div>
              {project?.project_type === "multi_file" && (
                <form onSubmit={sendProjectMessage} className="mt-4 border-t border-[#E5E7EB] pt-3 space-y-2" data-testid="ai-followup-chat">
                  <label htmlFor="ai-followup-message" className="text-xs font-semibold">Ask for another change</label>
                  <textarea id="ai-followup-message" value={followupInstruction} onChange={(event) => setFollowupInstruction(event.target.value)} maxLength={2000} rows={2} placeholder="Example: Add a pricing page and link it in the navigation…" className="w-full rounded-lg border border-[#D1D5DB] px-3 py-2 text-sm resize-y" disabled={followupLoading} />
                  <div className="flex items-center justify-between gap-3"><span className="text-[11px] text-gray-500">Updates this project; it does not start a new one.</span><button type="submit" disabled={followupLoading || followupInstruction.trim().length < 10} className="rounded-lg bg-[#00509E] px-4 py-2 text-xs font-semibold text-white disabled:opacity-50">{followupLoading ? "Updating…" : "Send to AI"}</button></div>
                </form>
              )}
            </div>
            <div className="rounded-xl border border-[#E5E7EB] bg-white p-4 md:p-5">
              <div className="flex items-center justify-between gap-3 mb-3"><h2 className="font-semibold text-sm">Live activity</h2><span className="text-[11px] text-gray-500">{agentSteps.filter((step) => step.status === "complete").length}/{agentSteps.length} complete</span></div>
              <ol className="space-y-3">
                {agentSteps.map((step, index) => (
                  <li key={step.label} className="flex items-start gap-3">
                    <span className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-[11px] font-bold ${step.status === "complete" ? "bg-emerald-100 text-emerald-700" : step.status === "running" ? "bg-blue-100 text-blue-700" : step.status === "failed" ? "bg-red-100 text-red-700" : step.status === "warning" ? "bg-amber-100 text-amber-800" : "bg-gray-100 text-gray-500"}`}>
                      {step.status === "complete" ? "✓" : step.status === "running" ? <Loader2 size={13} className="animate-spin" /> : step.status === "failed" ? "!" : step.status === "warning" ? "!" : step.status === "skipped" ? "–" : index + 1}
                    </span>
                    <div className="min-w-0"><div className="text-xs font-semibold">{step.label}</div>{step.detail && <p className="text-[11px] text-gray-500 mt-0.5">{step.detail}</p>}</div>
                  </li>
                ))}
              </ol>
            </div>
          </section>
        )}

        <div className="grid grid-cols-1 xl:grid-cols-[350px_minmax(0,1fr)] gap-5 items-start">
          <aside className="space-y-4">
            <form onSubmit={generate} className="bg-white border border-[#E5E7EB] rounded-sm shadow-sm p-5 space-y-4">
              <div className="flex items-center gap-2 font-semibold"><Sparkles size={17} className="text-[#00509E]" /> Create a project</div>
              <div>
                <label htmlFor="ai-mode" className="block text-sm font-medium mb-1">Project type</label>
                <select id="ai-mode" value={mode} onChange={(event) => setMode(event.target.value)} className="w-full h-10 border border-[#D1D5DB] rounded-sm px-3 text-sm bg-white">
                  <option value="multi_file">Full project (multiple files)</option>
                  <option value="html">Single HTML website</option>
                </select>
              </div>
              <div>
                <label htmlFor="ai-title" className="block text-sm font-medium mb-1">Project name <span className="text-gray-400">(optional)</span></label>
                <input id="ai-title" data-testid="ai-project-title" value={title} onChange={(event) => setTitle(event.target.value)} maxLength={80} placeholder="My business website" className="w-full h-10 border border-[#D1D5DB] rounded-sm px-3 text-sm" />
              </div>
              <div>
                <label htmlFor="ai-prompt" className="block text-sm font-medium mb-1">Describe what to build</label>
                <textarea id="ai-prompt" data-testid="ai-prompt-input" value={prompt} onChange={(event) => setPrompt(event.target.value)} minLength={mode === "multi_file" ? 30 : 20} maxLength={8000} rows={9} placeholder="Build a responsive tuition-centre website with a home page, course cards, enquiry form UI, contact section, and separate HTML, CSS and JavaScript files. Use React or another framework if requested." className="w-full border border-[#D1D5DB] rounded-sm p-3 text-sm leading-relaxed resize-y" />
                <div className="text-xs text-gray-500 text-right mt-1">{prompt.length}/8000</div>
              </div>
              {mode === "multi_file" && (
                <label className="flex items-start gap-2 rounded-sm border border-[#DCE6F2] bg-[#F7FAFE] p-3 text-xs text-gray-700">
                  <input type="checkbox" checked={autonomousBuildMode} onChange={(event) => setAutonomousBuildMode(event.target.checked)} className="mt-0.5" />
                  <span><strong className="block text-sm text-gray-900">Autonomous build mode</strong>Plan first, generate the project, launch a live preview (₹0.25), run browser checks, and queue bounded repair if checks fail. Planning costs ₹0.25; repairs are charged per attempt from ₹1.30 depending on workload.</span>
                </label>
              )}
              <button type="button" onClick={planProject} data-testid="ai-plan-button" disabled={planning || loading || prompt.trim().length < 30} className="w-full min-h-10 flex items-center justify-center gap-2 border border-[#00509E] text-[#00509E] hover:bg-blue-50 disabled:opacity-50 text-sm font-semibold rounded-sm px-4 py-2">
                {planning ? <><Loader2 size={15} className="animate-spin" /> Planning project…</> : <><Sparkles size={15} /> Plan before generating</>}
              </button>
              {planning && planningMessage && <p className="text-xs text-gray-600" role="status" data-testid="ai-planning-status">{planningMessage}</p>}
              <button type="submit" data-testid="ai-generate-button" disabled={loading || prompt.trim().length < (mode === "multi_file" ? 30 : 20)} className="w-full min-h-11 flex items-center justify-center gap-2 bg-[#00509E] hover:bg-[#003E7A] disabled:opacity-50 text-white text-sm font-semibold rounded-sm px-4 py-3">
                {loading ? <><Loader2 size={16} className="animate-spin" /> Generating project…</> : <><Sparkles size={16} /> Generate {mode === "multi_file" ? "full project" : "website"} <ArrowUpRight size={16} /></>}
              </button>
              <div className="rounded-sm border border-[#E5E7EB] bg-[#F8F9FA] p-3 space-y-2" data-testid="ai-task-pricing">
                <div className="text-xs font-semibold text-gray-800">Task pricing · all prices in INR</div>
                <div className="grid grid-cols-2 gap-x-3 gap-y-1 text-[11px] text-gray-600">
                  <span>Project plan</span><span className="text-right">₹0.25</span>
                  <span>Simple website</span><span className="text-right">from ₹1.80</span>
                  <span>Full project</span><span className="text-right">from ₹4.50</span>
                  <span>HTML revision</span><span className="text-right">₹0.70</span>
                  <span>Full-project revision / repair</span><span className="text-right">from ₹1.30</span>
                  <span>Live preview</span><span className="text-right">₹0.25</span>
                  <span>Visual inspection</span><span className="text-right">₹0.25 / screenshot</span>
                  <span>Browser smoke test</span><span className="text-right">₹0.40</span>
                </div>
                {mode === "multi_file" && <p className="text-[11px] font-semibold text-gray-700" data-testid="ai-generation-estimate">Current prompt estimate: ₹{generationEstimate.amount.toFixed(2)} ({generationEstimate.multiplier}× workload tier). This amount is checked before generation starts.</p>}
                <p className="text-[10px] leading-relaxed text-gray-500">The estimate updates as you edit your prompt. Your wallet is charged only if it can cover the full task cost; an insufficient balance is not deducted.</p>
              </div>
              {(adminTesting || walletUnlimited) ? <p className="text-xs text-emerald-700">Admin testing: customer credit limits are bypassed for this admin account. External AI-provider and infrastructure limits still apply.</p> : <div className="rounded-sm border border-blue-100 bg-blue-50 p-3 space-y-2" data-testid="ai-credit-wallet"><div className="flex items-center justify-between gap-2"><span className="flex items-center gap-2 text-sm font-semibold text-gray-800"><Wallet size={16} /> AI wallet balance</span><span className="text-base font-bold text-[#00509E]" data-testid="ai-credit-balance">{creditBalance == null ? "Loading…" : `₹${Number(creditBalance).toFixed(2)} available`}</span></div><p className="text-xs text-gray-600">New customer welcome balance: ₹5.00. Wallet balance is shown in rupees. Funds are added after payment verification.</p><div className="space-y-2"><label className="block text-xs font-medium text-gray-700" htmlFor="ai-credit-topup-amount">Choose your recharge amount (₹)</label><input id="ai-credit-topup-amount" data-testid="ai-credit-topup-amount" type="number" min="10" max="50000" step="1" value={topupAmount} onChange={(event) => setTopupAmount(event.target.value)} className="w-full rounded-sm border border-gray-300 px-3 py-2 text-sm" /><p className="text-xs text-gray-600">₹100 adds ₹100.00 to your wallet. Recharge above ₹500 receives an extra 10% bonus. Minimum ₹10.</p><div className="rounded-sm border border-gray-200 bg-white p-3 space-y-2" data-testid="ai-payment-methods">
  <p className="text-xs font-semibold text-gray-800">Supported payment apps</p>
  <div className="flex flex-wrap gap-2">
    {["Google Pay", "PhonePe", "Paytm", "BHIM UPI", "Amazon Pay"].map((method) => <span key={method} className="rounded-full border border-gray-200 bg-gray-50 px-2.5 py-1 text-[11px] font-medium text-gray-700">{method}</span>)}
  </div>
  <p className="text-[11px] leading-relaxed text-gray-500">Continue to the secure ZapUPI checkout to choose an available UPI app or payment flow. Available methods are controlled by the payment provider. Card and net-banking options are not shown because this integration does not currently document support for them.</p>
</div>
<div className="flex flex-wrap gap-2"><button type="button" onClick={startCreditTopup} disabled={!paymentsEnabled || topupBusy || !Number.isFinite(Number(topupAmount)) || Number(topupAmount) < 10 || Number(topupAmount) > 50000} className="inline-flex items-center gap-2 rounded-sm bg-[#00509E] px-3 py-2 text-xs font-semibold text-white disabled:opacity-50"><CreditCard size={14} /> {topupBusy ? "Please wait…" : paymentsEnabled ? `Continue · ₹${topupAmount || "0"}` : "Checkout unavailable"}</button>{topupOrderId && <button type="button" onClick={verifyCreditTopup} disabled={topupBusy} className="rounded-sm border border-[#00509E] px-3 py-2 text-xs font-semibold text-[#00509E] disabled:opacity-50">Verify payment</button>}</div></div>{!paymentsEnabled && <p className="text-xs text-amber-700" role="status">ZapUPI checkout is not enabled by the backend yet. The Add Credits option is ready, but live checkout requires the server payment switch and merchant credentials to be verified.</p>}</div>}
            </form>

            {projectPlan && (
              <section className="bg-white border border-[#E5E7EB] rounded-sm p-5 space-y-3" data-testid="ai-project-plan">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="font-semibold text-sm">Implementation plan</h2>
                  <button type="button" onClick={() => setProjectPlan(null)} className="text-xs text-[#00509E] hover:underline">Dismiss</button>
                </div>
                <p className="text-sm text-gray-700">{projectPlan.summary}</p>
                <ol className="space-y-3 list-decimal pl-5">
                  {projectPlan.steps.map((step) => (
                    <li key={step.id} className="text-sm">
                      <div className="font-medium">{step.title}</div>
                      <p className="text-xs text-gray-600 mt-1">{step.description}</p>
                      {step.files?.length > 0 && <p className="text-xs text-gray-500 mt-1">Files: {step.files.join(", ")}</p>}
                      {step.validation && <p className="text-xs text-gray-500 mt-1">Check: {step.validation}</p>}
                    </li>
                  ))}
                </ol>
                {projectPlan.risks?.length > 0 && <div className="text-xs text-amber-800 bg-amber-50 p-3 rounded"><strong>Things to review:</strong> {projectPlan.risks.join(" ")}</div>}
                <p className="text-xs text-gray-500">Planning only. No code has been executed or deployed.</p>
              </section>
            )}

            {project?.project_type === "multi_file" && (
              <section className="bg-white border border-[#E5E7EB] rounded-sm p-5 space-y-3" data-testid="ai-visual-inspector">
                <h2 className="font-semibold text-sm flex items-center gap-2"><Sparkles size={16} className="text-[#00509E]" /> Visual quality inspector</h2>
                <p className="text-xs text-gray-500">Capture screenshots of the running preview at desktop, tablet and mobile widths, then select up to three images together. Name files desktop, tablet or mobile to label them automatically; otherwise they are assigned in that order. Images are analyzed but not saved. Avoid screenshots containing passwords or private information. This is visual AI review, not automated browser interaction testing.</p>
                <input type="file" accept="image/png,image/jpeg,image/webp" multiple onChange={inspectScreenshot} disabled={visualInspecting} aria-label="Upload up to three viewport screenshots" className="w-full text-xs file:mr-3 file:rounded-sm file:border-0 file:bg-blue-50 file:px-3 file:py-2 file:text-xs file:font-semibold file:text-[#00509E] hover:file:bg-blue-100" />
                {visualInspecting && <p className="text-xs text-[#00509E]">Analyzing screenshot…</p>}
                {visualReport && (
                  <div className="space-y-3 border-t border-[#E5E7EB] pt-3" aria-live="polite">
                    <div className="flex items-center justify-between gap-3">
                      <span className="text-sm font-semibold">Visual quality estimate</span>
                      <span className="text-lg font-bold tabular-nums">{visualReport.score}/100</span>
                    </div>
                    <p className="text-xs text-gray-700">{visualReport.summary}</p>
                    {visualReport.findings?.map((finding, index) => (
                      <div key={index} className="border border-[#E5E7EB] rounded-sm p-3 space-y-1">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-semibold">{finding.title}</span>
                          <span className={`text-[10px] uppercase font-semibold ${finding.severity === "high" ? "text-red-700" : finding.severity === "good" ? "text-green-700" : "text-amber-700"}`}>{finding.severity}</span>
                        </div>
                        <p className="text-xs text-gray-600">{finding.detail}</p>
                        <p className="text-xs text-[#00509E]">Suggestion: {finding.recommendation}</p>
                      </div>
                    ))}
                    <p className="text-[11px] text-gray-500">{visualReport.limitations}</p>
                    <button
                      type="button"
                      onClick={repairFromVisualReport}
                      disabled={visualRepairing || !visualReport.findings?.some((finding) => finding.severity !== "good")}
                      className="w-full min-h-10 flex items-center justify-center gap-2 bg-[#00509E] text-white text-sm font-semibold rounded-sm px-4 py-2 disabled:opacity-50"
                      data-testid="ai-visual-repair-button"
                    >
                      {visualRepairing ? <><Loader2 size={15} className="animate-spin" /> Preparing visual fixes…</> : <><Sparkles size={15} /> Generate fixes from this report</>}
                    </button>
                  </div>
                )}
              </section>
            )}

            {project?.project_type === "multi_file" && (
              <section className="bg-white border border-[#E5E7EB] rounded-sm p-5 space-y-3">
                <h2 className="font-semibold text-sm flex items-center gap-2"><Sparkles size={16} className="text-[#00509E]" /> Fix a project error with AI</h2>
                <p className="text-xs text-gray-500">Paste a build or runtime error from your own testing. ZEROAXIS will propose corrected source files; review them before saving.</p>
                <textarea value={errorMessage} onChange={(event) => setErrorMessage(event.target.value)} maxLength={8000} rows={4} placeholder="Paste the error message here…" className="w-full border border-[#D1D5DB] rounded-sm p-3 text-sm resize-y" />
                <textarea value={repairInstruction} onChange={(event) => setRepairInstruction(event.target.value)} maxLength={2000} rows={2} placeholder="What should the AI fix?" className="w-full border border-[#D1D5DB] rounded-sm p-3 text-sm resize-y" />
                <button type="button" onClick={repairProject} disabled={repairing || errorMessage.trim().length < 5 || repairInstruction.trim().length < 10} className="w-full min-h-10 flex items-center justify-center gap-2 bg-[#00509E] text-white text-sm font-semibold rounded-sm px-4 py-2">
                  {repairing ? <><Loader2 size={15} className="animate-spin" /> Repairing files…</> : <><Sparkles size={15} /> Suggest AI repair</>}
                </button>
              </section>
            )}

            {project?.project_type === "html" && (
              <section className="bg-white border border-[#E5E7EB] rounded-sm p-5 space-y-3">
                <h2 className="font-semibold text-sm flex items-center gap-2"><Sparkles size={16} className="text-[#00509E]" /> Improve with AI</h2>
                <textarea data-testid="ai-revision-instruction" value={revisionInstruction} onChange={(event) => setRevisionInstruction(event.target.value)} maxLength={2000} rows={3} placeholder="Describe the changes you want." className="w-full border border-[#D1D5DB] rounded-sm p-3 text-sm resize-y" />
                <button type="button" onClick={reviseWithAI} disabled={revising || revisionInstruction.trim().length < 10} data-testid="ai-revise-button" className="w-full min-h-10 flex items-center justify-center gap-2 bg-[#00509E] text-white text-sm font-semibold rounded-sm px-4 py-2">
                  {revising ? <><Loader2 size={15} className="animate-spin" /> Updating…</> : <><Sparkles size={15} /> Improve website with AI</>}
                </button>
                {!adminTesting && <p className="text-xs text-gray-500">AI revision: ₹0.70 · project repair or multi-file revision: from ₹1.30 per operation · visual inspection: ₹0.25 per screenshot.</p>}
              </section>
            )}

            <section className="bg-white border border-[#E5E7EB] rounded-sm p-5">
              <div className="flex items-center justify-between mb-3"><h2 className="font-semibold text-sm flex items-center gap-2"><FolderOpen size={16} /> Recent projects</h2><button onClick={loadProjects} data-testid="ai-refresh-projects" className="text-xs text-[#00509E] hover:underline">Refresh</button></div>
              {projects.length === 0 ? <p className="text-sm text-gray-500">Your projects will appear here.</p> : (
                <div className="space-y-1 max-h-72 overflow-y-auto">
                  {projects.map((item) => <button key={item.id} onClick={() => openProject(item.id, item.project_type || "html")} disabled={opening} data-testid={`ai-project-${item.id}`} className="w-full text-left p-3 hover:bg-[#F8F9FA] border border-transparent hover:border-[#E5E7EB] rounded-sm">
                    <div className="text-sm font-medium truncate">{item.title}</div><div className="text-xs text-gray-500 mt-1">{item.created_at ? new Date(item.created_at).toLocaleDateString() : "Saved project"}</div>
                  </button>)}
                </div>
              )}
            </section>
          </aside>

          <section className="bg-white border border-[#E5E7EB] rounded-sm shadow-sm min-h-[620px]">
            <div className="min-h-14 px-4 md:px-5 py-2 border-b border-[#E5E7EB] flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-sm font-semibold"><Monitor size={16} /> {project?.project_type === "multi_file" ? "Project preview" : "Website preview"}</div>
              <div className="flex flex-wrap items-center gap-2">
                {project && !showCode && <><button type="button" onClick={() => setPreviewWidth("100%")} aria-label="Desktop preview" title="Desktop" className="zx-btn-outline text-xs"><Monitor size={14} /></button><button type="button" onClick={() => setPreviewWidth("768px")} aria-label="Tablet preview" title="Tablet" className="zx-btn-outline text-xs"><Tablet size={14} /></button><button type="button" onClick={() => setPreviewWidth("390px")} aria-label="Mobile preview" title="Mobile" className="zx-btn-outline text-xs"><Smartphone size={14} /></button><button type="button" onClick={() => setPreviewVersion((value) => value + 1)} aria-label="Refresh preview" title="Refresh preview" className="zx-btn-outline text-xs"><RefreshCw size={14} /></button></>}
                {project?.project_type === "multi_file" && <button onClick={() => setShowCode(!showCode)} className="zx-btn-outline text-xs flex items-center gap-1"><Code2 size={14} /> {showCode ? "Preview" : "Edit files"}</button>}
                {project?.project_type === "multi_file" && <button type="button" onClick={() => createLivePreview()} disabled={livePreviewLoading} className="zx-btn-primary text-xs flex items-center gap-1" data-testid="ai-live-preview-button"><Monitor size={14} /> {livePreviewLoading ? "Starting…" : "Run live preview"}</button>}
                {project?.project_type === "html" && <button onClick={() => setShowCode(!showCode)} data-testid="ai-toggle-code" className="zx-btn-outline text-xs flex items-center gap-1"><Code2 size={14} /> {showCode ? "Preview" : "View code"}</button>}
                {project && showCode && <button onClick={saveChanges} disabled={saving} data-testid="ai-save-html" className="zx-btn-primary text-xs flex items-center gap-1"><Save size={14} /> {saving ? "Saving…" : "Save changes"}</button>}
                {project && <button onClick={downloadProject} data-testid="ai-download-html" className="zx-btn-primary text-xs flex items-center gap-1"><Download size={14} /> {project.project_type === "multi_file" ? "Download ZIP" : "Download HTML"}</button>}
              </div>
            </div>

            {loading ? <div className="min-h-[560px] flex flex-col items-center justify-center text-center p-8"><div className="w-full max-w-md rounded-xl border border-[#E5E7EB] bg-white p-7 shadow-sm"><div className="mx-auto mb-5 flex h-14 w-14 items-center justify-center rounded-2xl bg-blue-50 text-[#00509E]"><Sparkles size={26} className="animate-pulse" /></div><div className="mb-2 flex items-center justify-center gap-2"><span className="h-2 w-2 rounded-full bg-emerald-500 animate-pulse" /><span className="text-xs font-semibold uppercase tracking-[0.16em] text-emerald-700">Agent working</span></div><h3 className="font-semibold text-lg mb-2">Building your project</h3><p className="text-sm text-gray-500">Understanding your request, preparing the project structure and creating your files. This can take a little while.</p><div className="mt-6 h-1.5 overflow-hidden rounded-full bg-gray-100"><div className="h-full w-1/3 rounded-full bg-[#00509E] animate-pulse" /></div><div className="mt-5 grid grid-cols-3 gap-2 text-[11px] text-gray-500"><span>Understand</span><span>Build</span><span>Prepare preview</span></div></div></div>
              : project ? (
                project.project_type === "multi_file" ? (
                  showCode ? (
                    <div className="grid grid-cols-1 md:grid-cols-[230px_minmax(0,1fr)] min-h-[650px]">
                      <div className="border-r border-[#E5E7EB] p-3 bg-[#F8F9FA]">
                        <div className="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-2">Project files ({Object.keys(files).length})</div>
                        <div className="flex gap-1 mb-3">
                          <input aria-label="New file path" value={newFilePath} onChange={(event) => setNewFilePath(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); addProjectFile(); } }} placeholder="src/new-file.js" className="min-w-0 flex-1 border border-[#D1D5DB] rounded px-2 py-2 text-xs" />
                          <button type="button" onClick={addProjectFile} className="px-2 py-1 rounded bg-[#00509E] text-white text-xs font-semibold" title="Add file">Add</button>
                        </div>
                        <div className="space-y-1">{Object.keys(files).sort().map((name) => <button key={name} onClick={() => setActiveFile(name)} className={`w-full text-left px-2 py-2 rounded text-xs flex items-center gap-2 break-all ${activeFile === name ? "bg-blue-100 text-blue-900" : "hover:bg-white"}`}><FileCode2 size={14} className="shrink-0" />{name}</button>)}</div>
                      </div>
                      <div className="min-w-0">
                        <div className="px-4 py-2 border-b border-[#E5E7EB] text-xs text-gray-500 font-mono flex items-center justify-between gap-2"><span className="truncate">{activeFile || "Select a file"}</span>{activeFile && <button type="button" onClick={removeActiveFile} className="text-red-600 hover:underline shrink-0">Delete file</button>}</div>
                        <textarea aria-label="Edit project file" spellCheck={false} value={files[activeFile] || ""} onChange={(event) => updateActiveFile(event.target.value)} disabled={!activeFile} className="w-full min-h-[610px] p-4 text-xs leading-relaxed bg-[#0A1128] text-gray-100 font-mono resize-y border-0 focus:outline-none" />
                      </div>
                    </div>
                  ) : livePreviewUrl ? <div className="w-full space-y-2 p-2 md:p-4"><div className="flex flex-wrap items-center gap-2"><button type="button" onClick={checkRuntimeDiagnostics} disabled={diagnosticsLoading} className="zx-btn-secondary text-xs" data-testid="ai-runtime-diagnostics-button">{diagnosticsLoading ? "Checking runtime…" : "Check runtime & logs"}</button><button type="button" onClick={runAutonomousRepair} disabled={autonomousJobBusy || !project?.id} className="zx-btn-primary text-xs" data-testid="ai-autonomous-repair">{autonomousJobBusy ? "Repair running…" : "Autonomous repair (up to 3 fixes)"}</button><button type="button" onClick={() => runBrowserSmokeTest()} disabled={browserTestRunning} className="zx-btn-primary text-xs" data-testid="ai-playwright-browser-test">{browserTestRunning ? "Testing in Chromium…" : "Run browser test"}</button><button type="button" onClick={runVisualIteration} disabled={visualIterationRunning || browserTestRunning || visualRepairing || !livePreviewUrl} className="zx-btn-primary text-xs" data-testid="ai-visual-iteration">{visualIterationRunning ? "Inspecting & improving…" : "Inspect & improve design"}</button>{runtimeDiagnostics?.health === "degraded" ? <button type="button" onClick={repairFromRuntimeDiagnostics} disabled={diagnosticsRepairing} className="zx-btn-primary text-xs" data-testid="ai-runtime-repair-button">{diagnosticsRepairing ? "Preparing repair…" : "Ask AI to fix runtime errors"}</button> : null}</div>{browserTestReport ? <section className="rounded-lg border border-[#D1D5DB] bg-white p-3 space-y-2" data-testid="ai-playwright-report"><p className="text-sm font-semibold">Playwright Chromium · {browserTestReport.status === "passed" ? "Smoke test passed" : ["queued", "running"].includes(browserTestReport.status) ? "Test running" : "Issues detected"}</p><p className="text-xs text-gray-600">HTTP {browserTestReport.http_status ?? "—"} · {browserTestReport.links_checked || 0} links · {browserTestReport.buttons_found || 0} buttons · {browserTestReport.forms_found || 0} forms · {browserTestReport.external_requests_blocked || 0} external requests blocked</p>{browserTestReport.failure_reason ? <p className="text-xs text-red-700">{browserTestReport.failure_reason}</p> : null}{(browserTestReport.page_errors || []).map((item, index) => <p key={index} className="text-xs text-red-700">Page error: {item}</p>)}{(browserTestReport.console_errors || []).map((item, index) => <p key={index} className="text-xs text-amber-700">Console: {item}</p>)}{browserTestReport.fatal_error ? <p className="text-xs text-red-700">{browserTestReport.fatal_error}</p> : null}{browserTestReport.screenshot_base64 ? <img alt="Playwright browser screenshot of the generated preview" className="w-full max-w-3xl border border-gray-200" src={"data:image/jpeg;base64," + browserTestReport.screenshot_base64} /> : null}<p className="text-[11px] text-gray-500">Smoke test only. It inspects the page and visible controls; it does not submit forms or click potentially destructive buttons. Non-local browser requests are blocked.</p></section> : null}{runtimeDiagnostics ? <section className="rounded-lg border border-[#D1D5DB] bg-white p-3 space-y-3" data-testid="ai-runtime-diagnostics"><div className="flex flex-wrap items-center gap-2"><span className={runtimeDiagnostics.health === "healthy" ? "h-2 w-2 rounded-full bg-green-600" : "h-2 w-2 rounded-full bg-amber-500"} /><p className="text-sm font-semibold">Runtime: {runtimeDiagnostics.health === "healthy" ? "Healthy" : "Needs attention"}</p><span className="text-xs text-gray-500">Sandbox: {runtimeDiagnostics.sandbox_state}</span></div>{(runtimeDiagnostics.issues || []).length ? <p className="text-xs text-amber-700">Issues: {runtimeDiagnostics.issues.join(", ")}</p> : <p className="text-xs text-gray-600">Expected processes and preview ports are running.</p>}<div className="grid gap-2 md:grid-cols-3">{(runtimeDiagnostics.processes || []).map((item) => <div key={item.name} className="rounded border border-gray-200 p-2"><p className="text-xs font-medium">{item.name}: {item.state}{item.exit_code !== null && item.exit_code !== undefined ? ` (exit ${item.exit_code})` : ""}</p>{item.logs ? <pre className="mt-2 max-h-36 overflow-auto whitespace-pre-wrap break-words text-[10px] text-gray-600">{item.logs}</pre> : <p className="mt-1 text-[10px] text-gray-500">No recent log output.</p>}</div>)}</div></section> : null}<p className="text-xs text-gray-600">Running in an isolated Daytona sandbox. This preview remains available for the configured session duration, then expires automatically.</p><iframe key={livePreviewUrl} title={project.title || "ZEROAXIS live preview"} data-testid="ai-live-preview-frame" sandbox={LIVE_PREVIEW_IFRAME_SANDBOX} referrerPolicy="no-referrer" src={livePreviewUrl} style={{ width: "100%", minHeight: "620px", display: "block" }} className="border border-[#D1D5DB] bg-white shadow-sm" /><a href={livePreviewUrl} target="_blank" rel="noreferrer" className="text-sm text-[#00509E] underline">Open preview in a new tab</a>{backendPreviewStatus === "running" && apiProxyStatus === "enabled" ? <div className="mt-3 rounded-lg border border-[#D1D5DB] bg-white p-3 space-y-1" data-testid="ai-backend-preview-status"><div className="flex items-center gap-2"><span className="inline-block h-2 w-2 rounded-full bg-green-600" /><p className="text-sm font-medium text-gray-800">Frontend and FastAPI backend are connected</p></div><p className="text-xs text-gray-600">Requests to /api are routed to the FastAPI service inside this isolated preview. Other page requests are routed to the frontend. Refresh the page after code changes; live hot-reload through the gateway is not supported yet.</p></div> : null}</div> : previewBlocker ? (
                    <div className="min-h-[560px] p-8 flex flex-col items-center justify-center text-center" role="status" data-testid="ai-preview-unavailable">
                      <Code2 size={28} className="text-[#00509E] mb-3" />
                      <h3 className="font-semibold mb-2">Live preview is not available for this project yet</h3>
                      <p className="text-sm text-gray-600 max-w-xl">{previewBlocker}</p>
                      <button type="button" onClick={() => setShowCode(true)} className="mt-4 zx-btn-primary text-sm">Open project files</button>
                    </div>
                  ) : previewDocument ? <div className="w-full overflow-auto bg-[#F1F3F5] p-2 md:p-4"><iframe key={previewVersion} title={project.title || "Generated project preview"} data-testid="ai-preview-frame" sandbox="allow-scripts" referrerPolicy="no-referrer" srcDoc={previewDocument} style={{ width: previewWidth, maxWidth: "100%", minHeight: "620px", margin: "0 auto", display: "block" }} className="border border-[#D1D5DB] bg-white shadow-sm" /></div> :
                    <div className="min-h-[560px] p-8 flex flex-col items-center justify-center text-center"><Code2 size={28} className="text-[#00509E] mb-3" /><h3 className="font-semibold mb-2">Preview could not be prepared</h3><p className="text-sm text-gray-500">Open Edit files to inspect the generated source. You can still save and download the project.</p></div>
                ) : showCode ? <textarea data-testid="ai-generated-code" aria-label="Edit generated HTML" spellCheck={false} value={editedHtml} onChange={(event) => setEditedHtml(event.target.value)} className="w-full min-h-[700px] p-5 text-xs leading-relaxed overflow-auto bg-[#0A1128] text-gray-100 font-mono resize-y border-0 focus:outline-none" />
                  : <div className="w-full overflow-auto bg-[#F1F3F5] p-2 md:p-4"><iframe key={previewVersion} title={project.title || "Generated website preview"} data-testid="ai-preview-frame" sandbox="" referrerPolicy="no-referrer" srcDoc={editedHtml || project.html} style={{ width: previewWidth, maxWidth: "100%", minHeight: "620px", margin: "0 auto", display: "block" }} className="border border-[#D1D5DB] bg-white shadow-sm" /></div>
              ) : <div className="min-h-[560px] flex flex-col items-center justify-center text-center p-8"><div className="w-14 h-14 border border-[#E5E7EB] rounded-sm flex items-center justify-center mb-4 text-[#00509E]"><Code2 size={25} /></div><h3 className="font-semibold mb-2">Your project preview will appear here</h3><p className="text-sm text-gray-500 max-w-md">Choose Full project to generate multiple source files, edit them, preview a static HTML entry page, and download a ZIP archive.</p></div>}

            {project?.project_type === "multi_file" && (
              <div className="border-t border-[#E5E7EB] p-4 md:p-5 space-y-3" data-testid="ai-project-diagnostics">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <h2 className="text-sm font-semibold">Project diagnostics</h2>
                    <p className="text-xs text-gray-500 mt-1">{projectDiagnostics.fileCount} files checked · {projectDiagnostics.errorCount} errors · {projectDiagnostics.warningCount} warnings</p>
                  </div>
                  <span className={`text-xs font-semibold px-2 py-1 rounded ${projectDiagnostics.errorCount ? "bg-red-50 text-red-700" : projectDiagnostics.warningCount ? "bg-amber-50 text-amber-800" : "bg-green-50 text-green-700"}`}>
                    {projectDiagnostics.errorCount ? "Needs fixes" : projectDiagnostics.warningCount ? "Review warnings" : "Basic checks passed"}
                  </span>
                </div>
                <div className="rounded border border-[#E5E7EB] bg-[#F8F9FA] p-3 space-y-2" data-testid="ai-sandbox-checks">
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <h3 className="text-xs font-semibold">Isolated source checks</h3>
                      <p className="text-[11px] text-gray-500 mt-1">Runs syntax and configuration checks in a disposable, network-denied environment. It does not run your app or create a live preview.</p>
                    </div>
                    {sandboxEnabled && (
                      <button type="button" onClick={runSandboxChecks} disabled={sandboxRunning || saving} className="shrink-0 min-h-9 px-3 py-2 rounded-sm bg-[#00509E] text-white text-xs font-semibold disabled:opacity-50" data-testid="ai-run-sandbox-checks">
                        {sandboxRunning ? "Checking…" : "Run checks"}
                      </button>
                    )}
                  </div>
                  {!sandboxEnabled && <p className="text-[11px] text-gray-500">Not enabled on this server. The account owner must review sandbox access and usage charges before enabling it.</p>}
                  {sandboxResult && (
                    <div className="space-y-2" aria-live="polite">
                      <p className={`text-xs font-semibold ${sandboxResult.status === "passed" ? "text-green-700" : "text-red-700"}`}>
                        {sandboxResult.status === "passed" ? "Checks passed" : "Checks failed"} · network access denied
                      </p>
                      {sandboxResult.parsedOutput?.errors?.map((item, index) => (
                        <p key={index} className="text-xs text-red-700">{item.file}: {item.error}</p>
                      ))}
                      {sandboxResult.parsedOutput?.warnings?.map((item, index) => (
                        <p key={index} className="text-xs text-amber-700">{item}</p>
                      ))}
                      {sandboxResult.output && <pre className="max-h-40 overflow-auto whitespace-pre-wrap rounded bg-white border border-[#E5E7EB] p-2 text-[10px] text-gray-700">{sandboxResult.output}</pre>}
                      {sandboxResult.cleanup_confirmed === false && <p className="text-xs text-amber-700">Sandbox cleanup could not be confirmed. The account owner should review the sandbox resource.</p>}
                    </div>
                  )}
                </div>
                <div className="space-y-2">
                  {projectDiagnostics.findings.map((finding, index) => (
                    <div key={index} className="flex gap-2 text-xs">
                      <span className={`font-bold uppercase ${finding.severity === "error" ? "text-red-700" : finding.severity === "warning" ? "text-amber-700" : "text-green-700"}`}>{finding.severity}</span>
                      <div><span className="font-semibold">{finding.title}</span><p className="text-gray-600 mt-0.5">{finding.detail}</p></div>
                    </div>
                  ))}
                </div>
                <p className="text-[11px] text-gray-500">These are source and preview-compatibility checks, not a full build, runtime, accessibility or security test. Framework projects still need an isolated build runtime for a live preview.</p>
              </div>
            )}
          </section>
        </div>
      </main>
    </div>
  );
}
