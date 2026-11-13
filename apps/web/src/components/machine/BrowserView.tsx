"use client";

import React, { useState, useEffect } from "react";
import { Globe, ArrowRight, RefreshCw, Camera, ShieldCheck, ExternalLink } from "lucide-react";
import { fetchBrowserStatus, performBrowserAction, fetchBrowserPreviewUrl } from "../../lib/api";
import { BrowserStatus } from "../../lib/types";

export const BrowserView: React.FC = () => {
  const [url, setUrl] = useState<string>("https://near.org");
  const [status, setStatus] = useState<BrowserStatus | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [previewKey, setPreviewKey] = useState<number>(Date.now());
  const [shot, setShot] = useState<string | null>(null);
  const [pageText, setPageText] = useState<string>("");
  const [selector, setSelector] = useState<string>("");
  const [typed, setTyped] = useState<string>("");
  const [note, setNote] = useState<string>("");

  const refreshShot = async () => {
    const next = await fetchBrowserPreviewUrl();
    setShot((old) => {
      if (old) URL.revokeObjectURL(old);
      return next;
    });
  };

  const act = async (action: string) => {
    setLoading(true);
    setNote("");
    const r = await performBrowserAction(action, undefined, selector || undefined, typed || (action === "scroll" ? "600" : undefined));
    if (!r) setNote("The board did not answer.");
    else if (!r.ok) setNote(r.error || "The action failed.");
    else if (typeof r.text === "string") setPageText(r.text);
    await loadStatus();
    await refreshShot();
    setLoading(false);
  };

  const loadStatus = async () => {
    const data = await fetchBrowserStatus();
    if (data && data.ok) {
      setStatus(data);
      if (data.url) setUrl(data.url);
    }
  };

  useEffect(() => {
    loadStatus();
    refreshShot();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleNavigate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!url.trim()) return;
    setLoading(true);
    setNote("");
    const r = await performBrowserAction("navigate", url);
    if (!r) setNote("The board did not answer.");
    else if (!r.ok) setNote(r.error || "Could not open the page.");
    else if (typeof r.text === "string") setPageText(r.text);
    await loadStatus();
    await refreshShot();
    setPreviewKey(Date.now());
    setLoading(false);
  };

  const handleScreenshot = async () => {
    setLoading(true);
    await performBrowserAction("screenshot");
    await loadStatus();
    await refreshShot();
    setPreviewKey(Date.now());
    setLoading(false);
  };

  return (
    <div className="flex-1 bg-[#101216] border border-[#1E222A] rounded p-4 flex flex-col gap-3 h-full min-h-0 font-mono">
      {/* Browser Controls Bar */}
      <div className="flex items-center justify-between border-b border-[#1A1D24] pb-3 gap-3">
        <form onSubmit={handleNavigate} className="flex-1 flex items-center gap-2">
          <div className="flex items-center gap-1.5 bg-[#090A0D] border border-[#1E222A] rounded px-3 py-1.5 flex-1 focus-within:border-[#00EC97] transition-colors">
            <Globe className="w-3.5 h-3.5 text-[#00EC97] shrink-0" />
            <input
              type="text"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="Enter URL to navigate on board (e.g. https://near.org)..."
              className="bg-transparent text-xs text-[#EDEDEF] focus:outline-none w-full font-mono"
            />
          </div>
          <button
            type="submit"
            disabled={loading}
            className="px-3.5 py-1.5 bg-[#14171E] hover:bg-[#1E222A] border border-[#1E222A] text-[#EDEDEF] hover:text-[#00EC97] text-xs font-mono rounded flex items-center gap-1.5 transition-colors"
          >
            {loading ? <RefreshCw className="w-3 h-3 animate-spin" /> : <ArrowRight className="w-3 h-3" />}
            <span>Go</span>
          </button>
        </form>

        <div className="flex items-center gap-2 shrink-0">
          <button
            onClick={handleScreenshot}
            disabled={loading}
            title="Take headless screenshot"
            className="p-2 text-[#7E8492] hover:text-[#EDEDEF] bg-[#090A0D] rounded border border-[#1E222A] transition-colors"
          >
            <Camera className="w-3.5 h-3.5" />
          </button>
          <a
            href={status?.url || url}
            target="_blank"
            rel="noreferrer"
            title="Open in new browser tab"
            className="p-2 text-[#7E8492] hover:text-[#00EC97] bg-[#090A0D] rounded border border-[#1E222A] transition-colors"
          >
            <ExternalLink className="w-3.5 h-3.5" />
          </a>
        </div>
      </div>

      {/* Browser Status Meta */}
      <div className="flex items-center justify-between text-[11px] text-[#7E8492] px-1">
        <div className="flex items-center gap-2 overflow-hidden">
          <span className="text-[#00EC97] flex items-center gap-1">
            <ShieldCheck className="w-3 h-3" /> Sandboxed Engine
          </span>
          <span className="text-[#3A404F]">|</span>
          <span className="text-[#EDEDEF] truncate">{status?.title || "No page open"}</span>
        </div>
        <span data-testid="browser-engine" className="shrink-0 text-[10px] text-[#555C6E]">{status?.engine || "..."}</span>
      </div>

      {/* Browser Viewport Canvas */}
      <div className="flex-1 bg-[#060709] border border-[#16181F] rounded overflow-hidden flex flex-col items-center justify-center relative min-h-0">
        <div className="w-full h-full p-2 flex items-center justify-center">
          {shot ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={shot}
              alt="Browser Preview"
              className="max-h-full max-w-full object-contain rounded border border-[#1E222A]/50 shadow-lg"
            />
          ) : pageText ? (
            <pre data-testid="browser-text" className="w-full h-full overflow-auto p-3 text-[11px] text-[#9CA3AF] whitespace-pre-wrap text-left">{pageText}</pre>
          ) : null}
        </div>

        {/* Fallback Overlay if no screenshot yet */}
        {!shot && !pageText && (
        <div className="absolute inset-0 flex flex-col items-center justify-center text-center p-6 text-[#555C6E] pointer-events-none gap-2">
          <Globe className="w-8 h-8 text-[#1E222A]" />
          <p className="text-xs font-mono max-w-md">
            Enter a URL above and press <b className="text-[#00EC97]">Go</b>. {status && !status.interactive ? "This board has no Chromium, so pages are read as text and cannot be clicked." : "Then click, type and scroll below."}
          </p>
        </div>
        )}
      </div>
      {note && <div role="status" className="text-[11px] text-amber-300">{note}</div>}
      <div className="flex items-center gap-1.5 text-[11px]">
        <input aria-label="Selector" value={selector} onChange={(e) => setSelector(e.target.value)} placeholder="CSS selector or text=Label" disabled={!status?.interactive} className="flex-1 bg-[#090A0D] border border-[#1E222A] rounded px-2 py-1 text-[#EDEDEF] disabled:opacity-40" />
        <input aria-label="Text to type" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="text / key / pixels" disabled={!status?.interactive} className="w-36 bg-[#090A0D] border border-[#1E222A] rounded px-2 py-1 text-[#EDEDEF] disabled:opacity-40" />
        {["click", "type", "press", "scroll", "back"].map((a) => (
          <button key={a} onClick={() => act(a)} disabled={loading || !status?.interactive} title={status?.interactive ? a : "Needs Chromium on the board"} className="px-2 py-1 border border-[#1E222A] rounded text-[#EDEDEF] disabled:opacity-40 hover:border-[#00EC97]/40 capitalize">{a}</button>
        ))}
      </div>
    </div>
  );
};
