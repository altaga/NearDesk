"use client";

import React, { useState, useEffect, useCallback } from "react";
import { Activity, RefreshCw, XCircle, Cpu, ScrollText, ShieldCheck, Rocket, Search, Play, Eye } from "lucide-react";
import {
  cancelJob,
  fetchChecksPlan,
  fetchJobLogs,
  fetchJobs,
  fetchRecipes,
  Proposal,
  Recipe,
  runChecks,
  runRecipe,
  startJob,
  startResearch,
} from "../../lib/api";
import { JobItem } from "../../lib/types";
import { buildPreviewHtml } from "../../lib/preview";

const STATUS_STYLE: Record<string, string> = {
  running: "bg-[#0E1512] text-[#00EC97] border-[#00EC97]/30",
  completed: "bg-[#0E1512] text-[#00EC97] border-[#00EC97]/30",
  failed: "bg-[#201012] text-red-400 border-red-500/20",
  lost: "bg-[#201012] text-red-400 border-red-500/20",
  stopped: "bg-[#14161C] text-[#7E8492] border-[#1E222A]",
};

const ago = (t?: number | null) => {
  if (!t) return "";
  const s = Math.max(0, Math.round(Date.now() / 1000 - t));
  return s < 90 ? `${s}s ago` : s < 5400 ? `${Math.round(s / 60)}m ago` : `${Math.round(s / 3600)}h ago`;
};

/** Real background jobs on the board: supervised processes, their logs, checks, deploy recipes and research. */
export const JobsPane: React.FC = () => {
  const [jobs, setJobs] = useState<JobItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [openLog, setOpenLog] = useState<string | null>(null);
  const [log, setLog] = useState("");
  const [recipes, setRecipes] = useState<Recipe[]>([]);
  const [plan, setPlan] = useState<Array<{ label: string; command: string }>>([]);
  const [notice, setNotice] = useState("");
  const [name, setName] = useState("");
  const [command, setCommand] = useState("");
  const [kind, setKind] = useState<"service" | "task">("task");
  const [topic, setTopic] = useState("");
  const [preview, setPreview] = useState<{ jobId: string; port: number; html?: string; note?: string; error?: string; updates: number; at?: number } | null>(null);

  const openPreview = (job: JobItem) => {
    if (job.port) setPreview({ jobId: job.id, port: job.port, updates: 0 });
  };

  // Live: while a preview is open, look at the page every 2.5 s and redraw it the moment it changes
  // (the agent edits a file and the page in front of you updates). Paused while the tab is hidden.
  const livePort = preview?.port;
  const liveJob = preview?.jobId;
  useEffect(() => {
    if (!livePort || !liveJob) return;
    let alive = true;
    let last = "";
    const tick = async () => {
      if (!alive || document.hidden) return;
      const r = await buildPreviewHtml(livePort);
      if (!alive) return;
      if ("error" in r) {
        setPreview((p) => (p && p.jobId === liveJob ? { ...p, error: r.error, html: undefined } : p));
        return;
      }
      if (r.html !== last) {
        const first = last === "";
        last = r.html;
        setPreview((p) => (p && p.jobId === liveJob ? { ...p, html: r.html, note: r.note, error: undefined, updates: first ? 0 : p.updates + 1, at: Date.now() } : p));
      }
    };
    tick();
    const t = setInterval(tick, 2500);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [livePort, liveJob]);

  const load = useCallback(async () => {
    setLoading(true);
    setJobs(await fetchJobs());
    setLoading(false);
  }, []);

  useEffect(() => {
    load();
    fetchRecipes().then(setRecipes);
    fetchChecksPlan().then(setPlan);
    const interval = setInterval(load, 4000);
    return () => clearInterval(interval);
  }, [load]);

  // keep the opened log fresh while the job runs
  useEffect(() => {
    if (!openLog) return;
    let alive = true;
    const pull = async () => alive && setLog(await fetchJobLogs(openLog));
    pull();
    const t = setInterval(pull, 2500);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [openLog]);

  const said = (p: Proposal, what: string) =>
    setNotice(p.ok ? `${what} is waiting for your approval (see the pending actions in the header).` : `Could not ask for ${what}: ${p.error}`);

  return (
    <div className="flex-1 bg-[#101216] border border-[#1E222A] rounded p-4 flex flex-col gap-3 h-full min-h-0 font-mono">
      <div className="flex items-center justify-between border-b border-[#1A1D24] pb-2.5">
        <div className="flex items-center gap-2">
          <Activity className="w-3.5 h-3.5 text-[#00EC97]" />
          <span className="text-xs font-semibold uppercase tracking-wider text-[#EDEDEF]">Background jobs on the board</span>
        </div>
        <button onClick={load} className="text-xs text-[#7E8492] hover:text-[#00EC97] flex items-center gap-1 transition-colors">
          <RefreshCw className={`w-3 h-3 ${loading ? "animate-spin" : ""}`} />
          <span>Sync</span>
        </button>
      </div>

      {/* Actions: everything that runs a command waits for the operator's approval */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-2 text-[11px]">
        <form
          className="flex flex-col gap-1.5 bg-[#090A0D] border border-[#1A1D24] rounded p-2"
          onSubmit={async (e) => {
            e.preventDefault();
            if (!name.trim() || !command.trim()) return;
            said(await startJob(name.trim(), command.trim(), kind), `"${name.trim()}"`);
            setName("");
            setCommand("");
          }}
        >
          <div className="flex items-center gap-1.5 text-[#EDEDEF]"><Play className="w-3 h-3 text-[#00EC97]" /> Run a command as a job</div>
          <div className="flex gap-1.5">
            <input aria-label="Job name" value={name} onChange={(e) => setName(e.target.value)} placeholder="name" className="w-28 bg-[#101216] border border-[#1E222A] rounded px-2 py-1 text-[#EDEDEF]" />
            <input aria-label="Job command" value={command} onChange={(e) => setCommand(e.target.value)} placeholder="npm run dev -- --port 3000" className="flex-1 bg-[#101216] border border-[#1E222A] rounded px-2 py-1 text-[#EDEDEF]" />
          </div>
          <div className="flex items-center gap-2 text-[#7E8492]">
            <label><input type="radio" checked={kind === "task"} onChange={() => setKind("task")} /> runs once</label>
            <label><input type="radio" checked={kind === "service"} onChange={() => setKind("service")} /> keeps running</label>
            <button type="submit" className="ml-auto px-2 py-1 border border-[#1E222A] rounded text-[#EDEDEF] hover:border-[#00EC97]/40">Ask to run</button>
          </div>
        </form>

        <div className="flex flex-col gap-1.5 bg-[#090A0D] border border-[#1A1D24] rounded p-2">
          <div className="flex items-center gap-1.5 text-[#EDEDEF]"><ShieldCheck className="w-3 h-3 text-[#00EC97]" /> Verify the project</div>
          <div className="text-[#7E8492]">
            {plan.length ? plan.map((p) => p.label).join(" · ") : "No linter, type checker, tests or audit found in the workspace."}
          </div>
          <div className="flex gap-1.5">
            <button disabled={!plan.length} onClick={async () => said(await runChecks(1), "The checks")} className="px-2 py-1 border border-[#1E222A] rounded text-[#EDEDEF] disabled:opacity-40 hover:border-[#00EC97]/40">Run checks</button>
            <button disabled={!plan.length} onClick={async () => said(await runChecks(3), "The checks (x3)")} className="px-2 py-1 border border-[#1E222A] rounded text-[#EDEDEF] disabled:opacity-40 hover:border-[#00EC97]/40" title="Runs the tests 3 times to spot flaky ones">Run x3 (flaky test hunt)</button>
          </div>
        </div>

        <div className="flex flex-col gap-1.5 bg-[#090A0D] border border-[#1A1D24] rounded p-2">
          <div className="flex items-center gap-1.5 text-[#EDEDEF]"><Rocket className="w-3 h-3 text-[#00EC97]" /> Deploy recipes</div>
          {recipes.length === 0 ? (
            <div className="text-[#7E8492]">None. Write <code>.desk/recipes.json</code> in the workspace: steps, a verify command and a rollback.</div>
          ) : (
            recipes.map((r) => (
              <div key={r.name} className="flex items-center justify-between gap-2">
                <span className="text-[#EDEDEF] truncate" title={(r.steps || []).join(" && ")}>{r.name} <span className="text-[#555C6E]">({(r.steps || []).length} steps{r.verify ? ", verified" : ""}{r.rollback?.length ? ", rollback" : ""})</span></span>
                <button onClick={async () => said(await runRecipe(r.name), `Deploy "${r.name}"`)} className="px-2 py-1 border border-[#1E222A] rounded text-[#EDEDEF] hover:border-[#00EC97]/40">Run</button>
              </div>
            ))
          )}
        </div>

        <form
          className="flex flex-col gap-1.5 bg-[#090A0D] border border-[#1A1D24] rounded p-2"
          onSubmit={async (e) => {
            e.preventDefault();
            if (!topic.trim()) return;
            const r = await startResearch(topic.trim());
            setNotice(r.ok ? "Research started in the background: follow it in Chat (it is its own conversation). The brief lands in research/." : `Could not start research: ${r.error}`);
            setTopic("");
          }}
        >
          <div className="flex items-center gap-1.5 text-[#EDEDEF]"><Search className="w-3 h-3 text-[#00EC97]" /> Research a topic</div>
          <div className="flex gap-1.5">
            <input aria-label="Research topic" value={topic} onChange={(e) => setTopic(e.target.value)} placeholder="e.g. Jetson Orin Nano power modes" className="flex-1 bg-[#101216] border border-[#1E222A] rounded px-2 py-1 text-[#EDEDEF]" />
            <button type="submit" className="px-2 py-1 border border-[#1E222A] rounded text-[#EDEDEF] hover:border-[#00EC97]/40">Start</button>
          </div>
        </form>
      </div>

      {notice && <div role="status" className="text-[11px] text-amber-300">{notice}</div>}

      {/* Jobs */}
      <div className="flex-1 overflow-y-auto pr-0.5 flex flex-col gap-2 min-h-0">
        {jobs.length === 0 && <div className="text-center py-6 text-[11px] text-[#555C6E]">No jobs yet. Anything you or the agent starts shows up here with its real status and output.</div>}
        {jobs.map((job) => (
          <div key={job.id} data-testid="job-row" className="bg-[#090A0D] border border-[#1A1D24] rounded p-3 flex flex-col gap-2">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 min-w-0">
                <span className={`text-[9px] uppercase px-1.5 py-0.5 rounded border font-medium ${STATUS_STYLE[job.status] || STATUS_STYLE.stopped}`}>{job.status}</span>
                <span className="text-xs font-semibold text-[#EDEDEF] truncate">{job.name}</span>
                <span className="text-[9px] text-[#555C6E] uppercase">{job.kind}</span>
              </div>
              <div className="flex items-center gap-2 text-[10px] text-[#7E8492] shrink-0">
                {job.status === "running" && (
                  <span className="flex items-center gap-1"><Cpu className="w-2.5 h-2.5 text-[#00EC97]" />{(job.cpu_usage ?? 0).toFixed(1)}%</span>
                )}
                {job.port ? <span>:{job.port}</span> : null}
                <span className="text-[#555C6E]">{ago(job.started_at)}</span>
              </div>
            </div>
            {job.command && <code className="text-[10px] text-[#9CA3AF] break-all">{job.command}</code>}
            {job.status !== "running" && job.exit_code !== undefined && job.exit_code !== null && (
              <div className="text-[10px] text-[#7E8492]">exit {job.exit_code}</div>
            )}
            {job.note && <div className="text-[10px] text-amber-300">{job.note}</div>}
            <div className="flex items-center justify-between text-[10px] text-[#555C6E] pt-1 border-t border-[#16181F]">
              <button onClick={() => setOpenLog(openLog === job.id ? null : job.id)} className="flex items-center gap-1 text-[#7E8492] hover:text-[#EDEDEF]">
                <ScrollText className="w-3 h-3" /> {openLog === job.id ? "Hide output" : "Output"}
              </button>
              {job.status === "running" && job.port ? (
                <button onClick={() => openPreview(job)} className="flex items-center gap-1 text-[#7E8492] hover:text-[#EDEDEF]">
                  <Eye className="w-3 h-3" /> Preview :{job.port}
                </button>
              ) : null}
              {job.status === "running" && (
                <button onClick={async () => { await cancelJob(job.id); load(); }} className="text-red-400 hover:text-red-300 flex items-center gap-1 hover:underline">
                  <XCircle className="w-3 h-3" /> Stop
                </button>
              )}
            </div>
            {preview?.jobId === job.id && (
              <div className="flex flex-col gap-1">
                {preview.error && <div className="text-[10px] text-amber-300">{preview.error}</div>}
                {!preview.error && !preview.html && <div className="text-[10px] text-[#7E8492]">Loading the page through the relay...</div>}
                {preview.html && (
                  <>
                    <iframe data-testid="job-preview" title={`Preview of ${job.name}`} sandbox="allow-scripts" srcDoc={preview.html} className="w-full h-72 bg-white rounded border border-[#1E222A]" />
                    <div className="flex justify-between text-[10px] text-[#555C6E]">
                      <span data-testid="preview-live">
                        <span className="text-[#00EC97]">● live</span> · redraws when the page changes ({preview.updates} change{preview.updates === 1 ? "" : "s"} seen{preview.at ? `, last ${new Date(preview.at).toLocaleTimeString()}` : ""}) · {preview.note}. Pages that call the board at run time may not fully work.
                      </span>
                      <button onClick={() => setPreview(null)} className="hover:text-[#EDEDEF]">Close</button>
                    </div>
                  </>
                )}
              </div>
            )}
            {openLog === job.id && (
              <pre data-testid="job-log" className="bg-[#050608] border border-[#16181F] rounded p-2 text-[10px] text-[#9CA3AF] max-h-56 overflow-auto whitespace-pre-wrap">{log || "(no output yet)"}</pre>
            )}
          </div>
        ))}
      </div>
    </div>
  );
};
