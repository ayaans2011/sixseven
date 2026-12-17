import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, ArrowUpRight, Code2, Download, FolderOpen, Loader2, Monitor, Sparkles } from "lucide-react";
import { toast } from "sonner";
import api, { formatApiErrorDetail } from "@/lib/api";

export default function AIWorkspace() {
  const [prompt, setPrompt] = useState("");
  const [title, setTitle] = useState("");
  const [project, setProject] = useState(null);
  const [projects, setProjects] = useState([]);
  const [loading, setLoading] = useState(false);
  const [opening, setOpening] = useState(false);
  const [remaining, setRemaining] = useState(5);
  const [showCode, setShowCode] = useState(false);
  const [editedHtml, setEditedHtml] = useState("");
  const [saving, setSaving] = useState(false);
  const [revisionInstruction, setRevisionInstruction] = useState("");
  const [revising, setRevising] = useState(false);
  const [revisionsRemaining, setRevisionsRemaining] = useState(5);

  const loadProjects = async () => {
    try {
      const [projectResponse, usageResponse] = await Promise.all([api.get("/ai/projects"), api.get("/ai/usage")]);
      setProjects(projectResponse.data);
      setRemaining(usageResponse.data.remaining);
      setRevisionsRemaining(usageResponse.data.revisions_remaining);
    } catch {
      // Keep the workspace usable even if project history is temporarily unavailable.
    }
  };

  useEffect(() => { loadProjects(); }, []);

  const generate = async (event) => {
    event.preventDefault();
    if (prompt.trim().length < 20) {
      toast.error("Describe the website in at least 20 characters.");
      return;
    }
    setLoading(true);
    setProject(null);
    try {
      const { data } = await api.post("/ai/generate", { prompt: prompt.trim(), title: title.trim() || undefined });
      setProject(data.project);
      setEditedHtml(data.project.html);
      setRemaining(data.remaining_today);
      await loadProjects();
      toast.success("Your website has been generated.");
    } catch (error) {
      toast.error(formatApiErrorDetail(error.response?.data?.detail) || "Generation failed.");
    } finally {
      setLoading(false);
    }
  };

  const openProject = async (id) => {
    setOpening(true);
    try {
      const { data } = await api.get(`/ai/projects/${id}`);
      setProject(data);
      setEditedHtml(data.html || "");
      setPrompt(data.prompt || "");
      setTitle(data.title || "");
      setShowCode(false);
    } catch (error) {
      toast.error(formatApiErrorDetail(error.response?.data?.detail));
    } finally {
      setOpening(false);
    }
  };

  const saveChanges = async () => {
    if (!project?.id || !editedHtml.trim()) return;
    setSaving(true);
    try {
      const { data } = await api.put(`/ai/projects/${project.id}`, {
        title: (title.trim() || project.title || "Untitled website"),
        html: editedHtml,
      });
      setProject(data);
      setEditedHtml(data.html);
      setTitle(data.title);
      await loadProjects();
      toast.success("Your changes have been saved.");
    } catch (error) {
      toast.error(formatApiErrorDetail(error.response?.data?.detail) || "Could not save your changes.");
    } finally {
      setSaving(false);
    }
  };

  const reviseWithAI = async () => {
    if (!project?.id || revisionInstruction.trim().length < 10) {
      toast.error("Describe the changes in at least 10 characters.");
      return;
    }
    setRevising(true);
    try {
      const { data } = await api.post(`/ai/projects/${project.id}/revise`, {
        instruction: revisionInstruction.trim(),
      });
      setProject(data.project);
      setEditedHtml(data.project.html);
      setRevisionsRemaining(data.remaining_today);
      setRevisionInstruction("");
      await loadProjects();
      toast.success("Your website has been updated.");
    } catch (error) {
      toast.error(formatApiErrorDetail(error.response?.data?.detail) || "AI revision failed.");
    } finally {
      setRevising(false);
    }
  };

  const downloadHtml = () => {
    if (!project?.html) return;
    const blob = new Blob([editedHtml || project.html], { type: "text/html;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `${(project.title || "zeroaxis-website").toLowerCase().replace(/[^a-z0-9]+/g, "-")}.html`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="min-h-screen bg-[#F8F9FA] text-[#0A1128]">
      <header className="h-16 bg-white border-b border-[#E5E7EB]">
        <div className="max-w-[1500px] mx-auto h-full px-4 md:px-8 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <Link to="/" aria-label="Back to ZEROAXIS" data-testid="ai-back-home" className="p-2 border border-[#E5E7EB] rounded-sm hover:bg-gray-50"><ArrowLeft size={17} /></Link>
            <div>
              <div className="font-serif text-lg font-bold">ZEROAXIS <span className="text-[#00509E]">AI</span></div>
              <div className="text-xs text-gray-500">Website workspace</div>
            </div>
          </div>
          <div className="text-xs text-gray-500 hidden sm:block">Up to 5 generations per day</div>
        </div>
      </header>

      <main className="max-w-[1500px] mx-auto p-4 md:p-8">
        <div className="mb-6">
          <p className="text-xs font-semibold tracking-[0.16em] text-[#00509E] uppercase mb-2">AI website builder</p>
          <h1 className="font-serif text-3xl md:text-4xl font-bold mb-2">Turn your idea into a website.</h1>
          <p className="text-gray-600 max-w-2xl">Describe the website you want. ZEROAXIS AI creates a responsive HTML page you can preview and download.</p>
        </div>

        <div className="grid grid-cols-1 xl:grid-cols-[350px_minmax(0,1fr)] gap-5 items-start">
          <aside className="space-y-4">
            <form onSubmit={generate} className="bg-white border border-[#E5E7EB] rounded-sm shadow-sm p-5 space-y-4">
              <div className="flex items-center gap-2 font-semibold"><Sparkles size={17} className="text-[#00509E]" /> Describe your website</div>
              <div>
                <label htmlFor="ai-title" className="block text-sm font-medium mb-1">Project name <span className="text-gray-400">(optional)</span></label>
                <input id="ai-title" data-testid="ai-project-title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={80} placeholder="My business website" className="w-full h-10 border border-[#D1D5DB] rounded-sm px-3 text-sm focus:outline-none focus:ring-1 focus:ring-[#00509E]" />
              </div>
              <div>
                <label htmlFor="ai-prompt" className="block text-sm font-medium mb-1">Your idea</label>
                <textarea id="ai-prompt" data-testid="ai-prompt-input" value={prompt} onChange={(e) => setPrompt(e.target.value)} minLength={20} maxLength={5000} rows={9} placeholder="Create a clean website for a local bakery. Include a home section, menu, opening hours, about section and contact details. Use warm colours and a mobile-friendly layout." className="w-full border border-[#D1D5DB] rounded-sm p-3 text-sm leading-relaxed resize-y focus:outline-none focus:ring-1 focus:ring-[#00509E]" />
                <div className="text-xs text-gray-500 text-right mt-1">{prompt.length}/5000</div>
              </div>
              <button type="submit" data-testid="ai-generate-button" disabled={loading || prompt.trim().length < 20} className="w-full min-h-11 flex items-center justify-center gap-2 bg-[#00509E] hover:bg-[#003E7A] disabled:opacity-50 text-white text-sm font-semibold rounded-sm px-4 py-3">
                {loading ? <><Loader2 size={16} className="animate-spin" /> Generating website…</> : <><Sparkles size={16} /> Generate website <ArrowUpRight size={16} /></>}
              </button>
              <p className="text-xs text-gray-500">Daily limit: {remaining} generation{remaining === 1 ? "" : "s"} remaining today. Generated pages are saved to your account.</p>
            </form>

            
            {project && (
              <section className="bg-white border border-[#E5E7EB] rounded-sm p-5 space-y-3">
                <h2 className="font-semibold text-sm flex items-center gap-2"><Sparkles size={16} className="text-[#00509E]" /> Improve with AI</h2>
                <textarea
                  data-testid="ai-revision-instruction"
                  value={revisionInstruction}
                  onChange={(event) => setRevisionInstruction(event.target.value)}
                  maxLength={2000}
                  rows={3}
                  placeholder="Example: Make the hero section more modern and add a testimonials section."
                  className="w-full border border-[#D1D5DB] rounded-sm p-3 text-sm resize-y focus:outline-none focus:ring-1 focus:ring-[#00509E]"
                />
                <button
                  type="button"
                  onClick={reviseWithAI}
                  disabled={revising || revisionInstruction.trim().length < 10}
                  data-testid="ai-revise-button"
                  className="w-full min-h-10 flex items-center justify-center gap-2 bg-[#00509E] hover:bg-[#003E7A] disabled:opacity-50 text-white text-sm font-semibold rounded-sm px-4 py-2"
                >
                  {revising ? <><Loader2 size={15} className="animate-spin" /> Updating website…</> : <><Sparkles size={15} /> Improve website with AI</>}
                </button>
                <p className="text-xs text-gray-500">{revisionsRemaining} AI revisions remaining today.</p>
              </section>
            )}

<section className="bg-white border border-[#E5E7EB] rounded-sm p-5">
              <div className="flex items-center justify-between mb-3">
                <h2 className="font-semibold text-sm flex items-center gap-2"><FolderOpen size={16} /> Recent projects</h2>
                <button onClick={loadProjects} data-testid="ai-refresh-projects" className="text-xs text-[#00509E] hover:underline">Refresh</button>
              </div>
              {projects.length === 0 ? (
                <p className="text-sm text-gray-500">Your generated websites will appear here.</p>
              ) : (
                <div className="space-y-1 max-h-72 overflow-y-auto">
                  {projects.map((item) => (
                    <button key={item.id} onClick={() => openProject(item.id)} disabled={opening} data-testid={`ai-project-${item.id}`} className="w-full text-left p-3 hover:bg-[#F8F9FA] border border-transparent hover:border-[#E5E7EB] rounded-sm">
                      <div className="text-sm font-medium truncate">{item.title}</div>
                      <div className="text-xs text-gray-500 mt-1">{item.created_at ? new Date(item.created_at).toLocaleDateString() : "Saved project"}</div>
                    </button>
                  ))}
                </div>
              )}
            </section>
          </aside>

          <section className="bg-white border border-[#E5E7EB] rounded-sm shadow-sm min-h-[620px]">
            <div className="h-14 px-4 md:px-5 border-b border-[#E5E7EB] flex items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-sm font-semibold"><Monitor size={16} /> Preview</div>
              <div className="flex items-center gap-2">
                {project && <button onClick={() => setShowCode(!showCode)} data-testid="ai-toggle-code" className="zx-btn-outline text-xs flex items-center gap-1"><Code2 size={14} /> {showCode ? "Preview" : "View code"}</button>}
                {project && showCode && <button onClick={saveChanges} disabled={saving} data-testid="ai-save-html" className="zx-btn-primary text-xs flex items-center gap-1">{saving ? "Saving…" : "Save changes"}</button>}
                {project && <button onClick={downloadHtml} data-testid="ai-download-html" className="zx-btn-primary text-xs flex items-center gap-1"><Download size={14} /> Download HTML</button>}
              </div>
            </div>
            {loading ? (
              <div className="min-h-[560px] flex flex-col items-center justify-center text-center p-8">
                <Loader2 size={28} className="animate-spin text-[#00509E] mb-4" />
                <h3 className="font-semibold mb-1">Building your website</h3>
                <p className="text-sm text-gray-500">This can take up to a minute. Keep this page open.</p>
              </div>
            ) : project ? (
              showCode ? (
                <textarea data-testid="ai-generated-code" aria-label="Edit generated HTML" spellCheck={false} value={editedHtml} onChange={(event) => setEditedHtml(event.target.value)} className="w-full min-h-[700px] p-5 text-xs leading-relaxed overflow-auto bg-[#0A1128] text-gray-100 font-mono resize-y border-0 focus:outline-none" />
              ) : (
                <iframe title={project.title || "Generated website preview"} data-testid="ai-preview-frame" sandbox="" referrerPolicy="no-referrer" srcDoc={editedHtml || project.html} className="w-full min-h-[560px] border-0 bg-white" />
              )
            ) : (
              <div className="min-h-[560px] flex flex-col items-center justify-center text-center p-8">
                <div className="w-14 h-14 border border-[#E5E7EB] rounded-sm flex items-center justify-center mb-4 text-[#00509E]"><Code2 size={25} /></div>
                <h3 className="font-semibold mb-2">Your preview will appear here</h3>
                <p className="text-sm text-gray-500 max-w-md">Enter a detailed description on the left and select Generate website. You can then preview the result, inspect its HTML, and download it.</p>
              </div>
            )}
          </section>
        </div>
      </main>
    </div>
  );
}
