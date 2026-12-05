"use client";

import React, { useState, useRef, useEffect } from "react";
import { CornerDownLeft, ChevronDown, ChevronRight, Terminal, Sparkles, Plus, Trash2, MessageSquare } from "lucide-react";
import { ChatMessage } from "../lib/types";
import {
  ChatTier,
  ChatSessionInfo,
  StoredChatMessage,
  createChatSession,
  fetchBoardCapabilities,
  fetchFleetRegistry,
  fetchCloudDevices,
  BoardCapabilities,
  deleteChatSessions,
  getChatSession,
  listChatSessions,
  pollChatTurn,
  sendToChatSession,
} from "../lib/api";
import { APPROVAL_RESULT_EVENT, approvalOutcomeText } from "../lib/approvalResult";
import { Markdown } from "./Markdown";
import { SwapInline } from "./SwapInline";
import { ApprovalRequest, IntentPreparation } from "../lib/types";

const AUTO_TIER = { id: "auto" as ChatTier, label: "Auto", hint: "Picks the right model for each message: this board's own model when it is enough, the cloud when it is not" };
const LOCAL_TIER = { id: "local" as ChatTier, label: "Local", hint: "Answers on this board with its own model: no credits, nothing leaves the device" };

const TIERS: Array<{ id: ChatTier; label: string; hint: string }> = [
  { id: "light", label: "Light", hint: "Qwen3.8-27B: fast, cheap, tools" },
  { id: "smart", label: "Smart", hint: "DeepSeek V4.1 Flash (TEE): reasoning, tools" },
  { id: "heavy", label: "Heavy", hint: "GLM 5.3 Flash (TEE): long agent tasks, tools" },
];

interface ChatStreamProps {
  onBudgetUpdate?: () => void;
  onApprovalUpdate?: () => void;
  pendingApprovalsCount?: number;
  onOpenApprovals?: () => void;
}

const INTRO: ChatMessage = {
  id: "intro-1",
  role: "assistant",
  content:
    "Nova online on this board. I run shell, files, jobs and hardware tools here; the desk reaches me through the cloud relay. Anything that executes a command, changes an existing file, or spends waits in your Approval Gate.",
  tier: "local_fast",
  timestamp: 0,
};

const fromStored = (m: StoredChatMessage): ChatMessage => ({
  id: `db-${m.id}`,
  role: m.role,
  content: m.content,
  tier: m.role === "assistant" ? m.meta?.tier : undefined,
  tools: m.meta?.tool_executions,
  timestamp: m.ts * 1000,
});

const PROGRESS_LABEL: Record<string, string> = { thinking: "Thinking", tool: "Using", tool_result: "Got result from" };

const QUICK_ACTIONS = [
  "Hardware telemetry & thermal metrics",
  "List running jobs and their status",
  "Show pending approvals waiting for me",
  "Summarize files in the workspace",
  "Inspect AI credit remaining for this account",
];

// four lines of 18px each; longer input scrolls inside the box
const INPUT_MAX_PX = 72;

export const ChatStream: React.FC<ChatStreamProps> = ({
  onBudgetUpdate,
  onApprovalUpdate,
  pendingApprovalsCount = 0,
  onOpenApprovals,
}) => {
  const [messages, setMessages] = useState<ChatMessage[]>([{ ...INTRO, timestamp: Date.now() }]);
  const [sessions, setSessions] = useState<ChatSessionInfo[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [progress, setProgress] = useState<string>("");
  const [relayUp, setRelayUp] = useState<boolean | null>(null);
  const [relayBoard, setRelayBoard] = useState<{
    board_id: string;
    shortDid: string | null;
  } | null>(null);
  const pollGen = useRef(0);
  const [input, setInput] = useState<string>("");
  const inputRef = useRef<HTMLTextAreaElement>(null);
  // grow with the text up to four lines, then scroll inside the box
  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, INPUT_MAX_PX)}px`;
  }, [input]);
  const [loading, setLoading] = useState<boolean>(false);
  const [tier, setTier] = useState<ChatTier>("light");
  const [caps, setCaps] = useState<BoardCapabilities | null>(null);
  const tiers = [...(caps?.auto_routing ? [AUTO_TIER] : []), ...(caps?.local_model.available ? [LOCAL_TIER] : []), ...TIERS];

  useEffect(() => {
    fetchBoardCapabilities().then((c) => {
      setCaps(c);
      // a board that offers routing starts on it
      if (c?.auto_routing) setTier((t) => (t === "light" ? "auto" : t));
    });
  }, []);
  const [expandedTools, setExpandedTools] = useState<Record<string, boolean>>({});
  const messagesEndRef = useRef<HTMLDivElement>(null);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages, loading]);

  // When the operator approves (or rejects) something in the approval queue, say what happened.
  useEffect(() => {
    const onResult = (event: Event) => {
      const resolved = (event as CustomEvent<ApprovalRequest>).detail;
      if (!resolved) return;
      setMessages((prev) => [
        ...prev,
        {
          id: `res-${resolved.id}`,
          role: "assistant",
          content: approvalOutcomeText(resolved),
          tier: "board",
          timestamp: Date.now(),
        },
      ]);
    };
    window.addEventListener(APPROVAL_RESULT_EVENT, onResult);
    return () => window.removeEventListener(APPROVAL_RESULT_EVENT, onResult);
  }, []);

  const toggleTool = (idxKey: string) => {
    setExpandedTools((prev) => ({ ...prev, [idxKey]: !prev[idxKey] }));
  };

  const refreshSessions = async () => {
    const list = await listChatSessions();
    if (list) setSessions(list);
  };

  /** Follow a turn that runs on the board until it is done. Closing the tab does not stop it. */
  const followTurn = async (sid: string, turnId: string) => {
    const gen = ++pollGen.current;
    setLoading(true);
    let after = 0;
    let state: string = "running";
    let misses = 0;
    while (state === "running" && gen === pollGen.current) {
      const ev = await pollChatTurn(turnId, after);
      if (!ev) {
        if (++misses > 20) break;
      } else {
        misses = 0;
        after = ev.next;
        state = ev.state;
        const last = ev.events[ev.events.length - 1];
        if (last && PROGRESS_LABEL[last.type]) setProgress(`${PROGRESS_LABEL[last.type]} ${last.name || last.tier || ""}`.trim());
      }
      if (state === "running") await new Promise((r) => setTimeout(r, 1200));
    }
    if (gen !== pollGen.current) return; // the operator switched chats
    const full = await getChatSession(sid);
    if (full) setMessages([{ ...INTRO, timestamp: full.created * 1000 }, ...full.messages.map(fromStored)]);
    setProgress("");
    setLoading(false);
    refreshSessions();
    onBudgetUpdate?.();
    onApprovalUpdate?.();
  };

  const openSession = async (sid: string) => {
    pollGen.current++;
    const full = await getChatSession(sid);
    if (!full) return;
    setSessionId(sid);
    setMessages([{ ...INTRO, timestamp: full.created * 1000 }, ...full.messages.map(fromStored)]);
    setLoading(false);
    setProgress("");
    if (full.running_turn) followTurn(sid, full.running_turn);
  };

  const newChat = () => {
    pollGen.current++;
    setSessionId(null);
    setMessages([{ ...INTRO, timestamp: Date.now() }]);
    setLoading(false);
    setProgress("");
  };

  const removeSession = async (sid: string) => {
    await deleteChatSessions([sid]);
    if (sid === sessionId) newChat();
    refreshSessions();
  };

  // On open: list the chats and resume the latest one (a turn may still be running on the board).
  useEffect(() => {
    (async () => {
      const list = await listChatSessions();
      if (!list) return;
      setSessions(list);
      if (list[0]) openSession(list[0].id);
    })();
    return () => {
      pollGen.current++;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Remote-agent presence: trust the cloud device list (outbound WS), not only
  // an exact board_id match against the on-chain registry label.
  useEffect(() => {
    let cancelled = false;
    const tick = async () => {
      const [reg, devices] = await Promise.all([fetchFleetRegistry(), fetchCloudDevices()]);
      if (cancelled) return;
      const liveFromFleet = (reg?.boards || []).find((b) => !!b.connected) || null;
      const liveDevice = devices.find((d) => d.online) || null;
      const up = !!(liveFromFleet || liveDevice);
      setRelayUp(up);
      if (!up) {
        setRelayBoard(null);
        return;
      }
      if (liveFromFleet) {
        const pk = (liveFromFleet.declaration_pubkey || "").trim();
        setRelayBoard({
          board_id: liveFromFleet.board_id,
          shortDid: pk ? `did:near:${pk.slice(0, 8)}…${pk.slice(-6)}` : null,
        });
        return;
      }
      setRelayBoard({
        board_id: liveDevice!.board_id || liveDevice!.name || liveDevice!.id,
        shortDid: null,
      });
    };
    tick();
    const id = setInterval(tick, 8000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, []);

  const handleSend = async (textToSend?: string) => {
    const text = textToSend || input;
    if (!text.trim() || loading) return;

    setMessages((prev) => [...prev, { id: `usr-${Date.now()}`, role: "user", content: text, timestamp: Date.now() }]);
    setInput("");
    setLoading(true);
    setProgress("Sending");

    let sid = sessionId;
    if (!sid) {
      const created = await createChatSession();
      sid = created?.id ?? null;
      if (sid) setSessionId(sid);
    }
    const sent = sid
      ? await sendToChatSession(sid, text, tier)
      : { error: "Could not open a chat session through the cloud relay.", turn_id: undefined };
    if (!sid || !sent.turn_id) {
      setMessages((prev) => [
        ...prev,
        {
          id: `err-${Date.now()}`,
          role: "assistant",
          content: sent.error || "The remote agent did not accept the message.",
          timestamp: Date.now(),
        },
      ]);
      setLoading(false);
      setProgress("");
      return;
    }
    await followTurn(sid, sent.turn_id);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  return (
    <div className="flex h-full bg-[#0B0D11] border border-[#1A1D24] rounded-lg overflow-hidden">
    <aside aria-label="Chats" className="hidden md:flex w-48 shrink-0 flex-col border-r border-[#181B22] bg-[#0E1015]">
      <button
        onClick={newChat}
        className="m-2 flex items-center gap-1.5 text-[11px] font-mono text-[#EDEDEF] bg-[#14161D] hover:bg-[#1B1E27] border border-[#20242E] px-2 py-1.5 rounded"
      >
        <Plus className="w-3 h-3 text-[#00EC97]" /> New chat
      </button>
      <div className="flex-1 overflow-y-auto px-1.5 pb-2 flex flex-col gap-0.5">
        {sessions.map((c) => (
          <div
            key={c.id}
            className={`group flex items-center gap-1 rounded px-1.5 py-1 text-[11px] font-mono ${
              c.id === sessionId ? "bg-[#16191F] text-[#EDEDEF]" : "text-[#7E8492] hover:text-[#EDEDEF] hover:bg-[#12141A]"
            }`}
          >
            <button onClick={() => openSession(c.id)} className="flex-1 flex items-center gap-1.5 text-left truncate" title={c.title}>
              <MessageSquare className="w-3 h-3 shrink-0 text-[#555C6E]" />
              <span className="truncate">{c.title}</span>
            </button>
            <button onClick={() => removeSession(c.id)} aria-label={`Delete chat ${c.title}`} className="opacity-0 group-hover:opacity-100 text-[#7E8492] hover:text-red-400">
              <Trash2 className="w-3 h-3" />
            </button>
          </div>
        ))}
      </div>
    </aside>
    <div className="flex flex-col flex-1 min-w-0">
      {relayUp === false && (
        <div
          role="status"
          className="px-3 py-1.5 text-[11px] font-mono text-amber-200 bg-amber-500/10 border-b border-amber-500/25"
        >
          Agent relay is down — waiting for the board to dial out. Open Fleet for RELAY status.
        </div>
      )}
      {relayUp === true && relayBoard && (
        <div
          role="status"
          className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-1.5 text-[11px] font-mono text-[#A7F3D0] bg-[#0E1512] border-b border-[#00EC97]/25"
        >
          <span className="inline-flex items-center gap-1.5">
            <span className="w-1.5 h-1.5 rounded-full bg-[#00EC97]" aria-hidden />
            RELAY UP
          </span>
          <span className="text-[#6B7280]">·</span>
          <span className="text-[#EDEDEF] truncate" title={relayBoard.board_id}>
            {relayBoard.board_id}
          </span>
          {relayBoard.shortDid ? (
            <>
              <span className="text-[#6B7280]">·</span>
              <span className="text-[#9CA3AF] truncate" title={relayBoard.shortDid}>
                {relayBoard.shortDid}
              </span>
            </>
          ) : null}
          <span className="text-[#6B7280] ms-auto">outbound cloud path</span>
        </div>
      )}
      {pendingApprovalsCount > 0 && onOpenApprovals && (
        <div
          role="status"
          className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-1.5 text-[11px] font-mono text-amber-100 bg-amber-500/10 border-b border-amber-500/25"
        >
          <span>
            Approval Gate: {pendingApprovalsCount} pending action
            {pendingApprovalsCount === 1 ? "" : "s"} waiting for you
          </span>
          <button
            type="button"
            onClick={onOpenApprovals}
            className="ms-auto px-2 py-0.5 rounded bg-amber-400/90 hover:bg-amber-300 text-[#08090B] font-semibold text-[10px] uppercase tracking-wider min-h-8"
          >
            Review
          </button>
        </div>
      )}
      {/* Messages Scroll Area */}
      <div className="flex-1 overflow-y-auto p-5 flex flex-col gap-5">
        {messages.map((msg) => {
          const isUser = msg.role === "user";
          return (
            <div key={msg.id} className="flex flex-col gap-1.5 max-w-3xl">
              {/* Header Label */}
              <div className="flex items-center gap-2 text-[10px] font-mono text-[#585F70]">
                <span className={isUser ? "text-[#EDEDEF] font-medium" : "text-[#00EC97] font-medium"}>
                  {isUser ? "Operator" : "Nova"}
                </span>
                {msg.tier && (
                  <span className="text-[9px] uppercase px-1 py-0.2 bg-[#14171E] text-[#7E8492] rounded-sm">
                    {msg.tier}
                  </span>
                )}
                <span className="text-[#323744]">·</span>
                <span>{new Date(msg.timestamp).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
              </div>

              {/* Message Body */}
              <div className={`text-xs leading-relaxed ${isUser ? "text-[#EDEDEF] pl-1" : "text-[#B4BAC7] pl-1 font-normal"}`}>
                {isUser ? <div className="whitespace-pre-wrap">{msg.content}</div> : <Markdown text={msg.content} />}
              </div>

              {/* A quote becomes a decision right here: review the terms, authorize, nothing moves before that */}
              {msg.tools?.map((t, idx) => {
                const out = t.output as { ok?: boolean; chain_in?: string; request?: { asset_in: string; asset_out: string; amount_in: string; recipient?: string } } | undefined;
                if (t.tool === "near_swap_prepare") {
                  const prep = t.output as IntentPreparation | undefined;
                  if (!prep?.approval_id || !prep.intent) return null;
                  return <SwapInline key={`${msg.id}-exec-${idx}`} prepared={prep} onChanged={onApprovalUpdate} />;
                }
                if (t.tool !== "near_intent_quote" || !out?.ok || !out.request) return null;
                return <SwapInline key={`${msg.id}-exec-${idx}`} request={out.request} chainIn={out.chain_in} onChanged={onApprovalUpdate} />;
              })}

              {/* Collapsible Tools */}
              {msg.tools && msg.tools.length > 0 && (
                <div className="flex flex-col gap-1.5 mt-2 pl-1">
                  {msg.tools.map((t, idx) => {
                    const key = `${msg.id}-${idx}`;
                    const isExpanded = expandedTools[key];
                    return (
                      <div key={key} className="bg-[#101217] border border-[#1E222B] rounded text-[11px] font-mono overflow-hidden">
                        <button
                          onClick={() => toggleTool(key)}
                          className="w-full px-3 py-1.5 flex items-center justify-between text-[#8E95A5] hover:text-[#EDEDEF] hover:bg-[#15181F] transition-colors"
                        >
                          <div className="flex items-center gap-2">
                            <Terminal className="w-3 h-3 text-[#00EC97]" />
                            <span>Tool: {t.tool}</span>
                          </div>
                          {isExpanded ? <ChevronDown className="w-3 h-3" /> : <ChevronRight className="w-3 h-3" />}
                        </button>
                        {isExpanded && (
                          <div className="p-3 bg-[#08090C] border-t border-[#1A1D24] text-[10px] text-[#7E8492] overflow-x-auto max-h-48">
                            <pre>{JSON.stringify(t.output, null, 2)}</pre>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          );
        })}

        {loading && (
          <div className="flex items-center gap-2 text-xs text-[#6B7280] font-mono py-2 pl-1">
            <Sparkles className="w-3 h-3 text-[#00EC97] animate-spin" />
            <span>{progress ? `${progress}...` : "Processing reasoning routine..."}</span>
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      {/* Suggested Quick Prompts */}
      <div className="px-4 py-2 bg-[#0E1015] border-t border-[#181B22] flex items-center gap-2 overflow-x-auto select-none">
        <span className="text-[10px] font-mono text-[#4C5261] uppercase tracking-wider shrink-0">Prompts:</span>
        {QUICK_ACTIONS.map((action, idx) => (
          <button
            key={idx}
            onClick={() => handleSend(action)}
            disabled={loading}
            className="text-[11px] text-[#7E8492] hover:text-[#EDEDEF] bg-[#14161D] hover:bg-[#1B1E27] border border-[#20242E] px-2.5 py-1 rounded shrink-0 transition-colors"
          >
            {action}
          </button>
        ))}
      </div>

      {/* Input Box */}
      <div className="p-3 bg-[#0B0D11] border-t border-[#181B22]">
        <div className="flex items-center gap-1.5 mb-2" role="radiogroup" aria-label="Inference tier">
          {tiers.map((t) => (
            <button
              key={t.id}
              role="radio"
              aria-checked={tier === t.id}
              title={t.hint}
              onClick={() => setTier(t.id)}
              className={`text-[10px] font-mono uppercase px-2 py-0.5 rounded border transition-colors ${
                tier === t.id
                  ? "text-black bg-[#00EC97] border-[#00EC97]"
                  : "text-[#7E8492] bg-[#14161D] border-[#20242E] hover:text-[#EDEDEF]"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
        <div className="relative flex items-center bg-[#101217] border border-[#1E222A] focus-within:border-[#00EC97]/50 rounded-lg p-2 transition-colors">
          <textarea
            ref={inputRef}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Instruct Nova (e.g. 'Check thermal status', 'List jobs', 'Draft a file')..."
            rows={1}
            style={{ lineHeight: "18px", maxHeight: `${INPUT_MAX_PX}px` }}
            className="w-full bg-transparent text-xs text-[#EDEDEF] placeholder-[#505666] resize-none font-sans pr-10 overflow-y-auto"
          />
          <button
            onClick={() => handleSend()}
            disabled={!input.trim() || loading}
            className="absolute right-2 p-1.5 text-black bg-[#00EC97] hover:bg-[#00FFA3] disabled:opacity-20 disabled:hover:bg-[#00EC97] rounded transition-colors"
          >
            <CornerDownLeft className="w-3 h-3" />
          </button>
        </div>
      </div>
    </div>
    </div>
  );
};
