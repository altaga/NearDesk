"use client";

import { DEFAULT_NETWORK } from "../../lib/rpc";
import React, { useState, useEffect } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  MessageSquare,
  Terminal,
  Cpu,
  ShieldCheck,
  Radio,
  BookOpen,
  KeyRound,
  History,
  Coins,
  Fingerprint,
  SlidersHorizontal,
  ArrowLeft,
  Lock,
  WifiOff,
  CircleSlash,
  AlertTriangle,
} from "lucide-react";
import { DeskHeader } from "../../components/DeskHeader";
import { TelemetryBar } from "../../components/TelemetryBar";
import { ChatStream } from "../../components/ChatStream";
import { MachineView } from "../../components/machine/MachineView";
import { BoardDashboard } from "../../components/board/BoardDashboard";
import { NEARSovereignHub } from "../../components/near/NEARSovereignHub";
import { FleetPane } from "../../components/fleet/FleetPane";
import { LibraryPane } from "../../components/library/LibraryPane";
import { ChainSignaturesCard } from "../../components/ChainSignaturesCard";
import { IntentSwapCard } from "../../components/IntentSwapCard";
import { AgentFencingCard } from "../../components/AgentFencingCard";
import { AuditTrailCard } from "../../components/AuditTrailCard";
import { AgentEconomyCard } from "../../components/AgentEconomyCard";
import { AgentDIDCard } from "../../components/AgentDIDCard";
import { TerminalDrawer } from "../../components/TerminalDrawer";
import { ApprovalModal } from "../../components/ApprovalModal";
import { OnboardingWizard } from "../../components/OnboardingWizard";
import { WalletLoginModal } from "../../components/WalletLoginModal";
import { BootScreen } from "../../components/BootScreen";
import {
  WalletSession,
  getStoredWalletSession,
  clearWalletSessionAsync,
  disconnectAndRedirectToLogin,
  restoreWalletSessionFromIdentity,
} from "../../lib/wallet";
import {
  fetchTelemetry,
  fetchBudget,
  fetchApprovals,
  fetchOnChainAccount,
  fetchFleetRegistry,
  checkSession,
} from "../../lib/api";
import {
  TelemetryData,
  BudgetStatus,
  ApprovalRequest,
  NearAccountStatus,
  FleetRegistry,
} from "../../lib/types";

/** Breaking (Continuity): view id `near` was renamed to `chain` — bookmarks with view=near no longer match. */
export type DeskMainView = "chat" | "machine" | "board" | "chain" | "fleet" | "library";
type RightPanelTab = "chain_intents" | "security_fencing" | "audit_trail" | "agent_economy" | "did_identity";
type LinkState = "checking" | "online" | "offline";

export default function DashboardPage() {
  const router = useRouter();
  const [activeView, setActiveView] = useState<DeskMainView>("chat");
  const [telemetry, setTelemetry] = useState<TelemetryData | null>(null);
  const [budget, setBudget] = useState<BudgetStatus | null>(null);
  const [account, setAccount] = useState<NearAccountStatus | null>(null);
  const [approvals, setApprovals] = useState<ApprovalRequest[]>([]);
  const [isApprovalOpen, setIsApprovalOpen] = useState<boolean>(false);
  const [isOnboardingOpen, setIsOnboardingOpen] = useState<boolean>(false);
  const [isWalletModalOpen, setIsWalletModalOpen] = useState<boolean>(false);
  const [walletSession, setWalletSession] = useState<WalletSession | null>(null);
  const [activeRightTab, setActiveRightTab] = useState<RightPanelTab>("chain_intents");
  const [isBooting, setIsBooting] = useState<boolean>(true);
  const [bootError, setBootError] = useState<string | null>(null);
  const [linkState, setLinkState] = useState<LinkState>("checking");
  const [fleetRegistry, setFleetRegistry] = useState<FleetRegistry | null>(null);

  /**
   * The state of the hardware registry, read from the chain.
   *
   * - `loading`   : we have not read it yet (nothing is known).
   * - `has-boards`: the operator has at least one board registered under
   *                 this account: the desk is fully usable.
   * - `empty`     : the chain answered and this account has NO board. That is
   *                 a confirmed fact, so the rest of the desk stays locked:
   *                 there is no hardware to act on.
   * - `unreadable`: the chain could not be read. That is NOT the same as
   *                 empty, so the desk is not locked on a guess.
   */
  const registryState: "loading" | "has-boards" | "empty" | "unreadable" =
    fleetRegistry === null
      ? "loading"
      : fleetRegistry.chain_error
      ? "unreadable"
      : fleetRegistry.boards.length > 0
      ? "has-boards"
      : "empty";

  // Visitors (read-only evaluators and /judges sandbox users) reach the cloud's open boards; they never pair one.
  const isJudge = walletSession?.role === "judge_readonly" || walletSession?.role === "judge_sandbox";
  // Operators lock on an empty on-chain registry. Evaluators never own chain
  // boards: their fleet comes from cloud demo devices (merged in fetchFleetRegistry).
  const deskLocked = registryState === "empty";

  // While the desk is locked the fleet IS the desk: we do not even paint the
  // other views for one frame.
  const effectiveView: DeskMainView = deskLocked ? "fleet" : activeView;

  const refreshState = async () => {
    const [t, b, a, acc, registry] = await Promise.all([
      fetchTelemetry(),
      fetchBudget(),
      fetchApprovals(),
      fetchOnChainAccount(),
      fetchFleetRegistry(),
    ]);
    if (t) setTelemetry(t);
    if (b) setBudget(b);
    if (a) setApprovals(a);
    if (acc) setAccount(acc);
    if (registry) setFleetRegistry(registry);
  };

  // The server tells us whether the stored session is still valid. An
  // unreachable server is NOT a rejection: only an explicit 401/403 ends
  // the operator session.
  const validateSession = async (): Promise<boolean> => {
    const result = await checkSession();
    if (result.status === "unauthorized") {
      await clearWalletSessionAsync();
      window.location.replace("/login");
      return false;
    }
    setLinkState(result.status === "valid" ? "online" : "offline");
    return true;
  };

  // Boot sequence: restore the stored operator session and open the desk.
  // The desk does NOT wait for the edge node: session and device are two
  // separate things, so the UI is usable (and honest about being offline)
  // even with no board attached.
  useEffect(() => {
    let cancelled = false;

    const boot = async () => {
      // Cookie is the gate. localStorage alone never authorizes the desk.
      const cookieCheck = await checkSession();
      if (cancelled) return;

      if (cookieCheck.status === "unauthorized") {
        await clearWalletSessionAsync();
        window.location.replace("/login");
        return;
      }
      if (cookieCheck.status === "offline") {
        // Unreachable BFF is not logout — stay on boot with an honest error.
        setBootError(
          "Cannot reach the desk session service. Check your connection and reload."
        );
        setIsBooting(false);
        return;
      }

      const sess =
        restoreWalletSessionFromIdentity(cookieCheck.identity) ||
        getStoredWalletSession();
      if (!sess) {
        window.location.replace("/login");
        return;
      }
      setWalletSession(sess);

      const sessionOk = await validateSession();
      if (!sessionOk || cancelled) return;

      // The registry decides what the operator can open: it says which
      // hardware is registered under this account, on chain. We read it
      // BEFORE painting the desk, so the first screen is already the right
      // one instead of a flash of a view that is about to be locked.
      const registry = await fetchFleetRegistry();
      if (!cancelled) setFleetRegistry(registry);

      if (!cancelled) setIsBooting(false);

      if (!cancelled) refreshState();
    };

    boot();
    const interval = setInterval(refreshState, 4000);
    const sessionInterval = setInterval(validateSession, 20000);
    return () => {
      cancelled = true;
      clearInterval(interval);
      clearInterval(sessionInterval);
    };
  }, []);

  // Without a board there is nothing to control, so the desk opens on the
  // fleet and stays there until a board is registered.
  useEffect(() => {
    if (deskLocked && activeView !== "fleet") {
      setActiveView("fleet");
    }
  }, [deskLocked, activeView]);

  // Continuity: deep links like ?view=near (renamed to chain) and ?view=fleet.
  useEffect(() => {
    if (typeof window === "undefined") return;
    const raw = new URLSearchParams(window.location.search).get("view");
    if (!raw) return;
    const mapped: DeskMainView = raw === "near" ? "chain" : (raw as DeskMainView);
    const allowed: DeskMainView[] = ["chat", "machine", "board", "chain", "fleet", "library"];
    if (allowed.includes(mapped)) setActiveView(mapped);
  }, []);

  // Sync wallet session on mount and upon changes
  useEffect(() => {
    const syncWallet = () => {
      const sess = getStoredWalletSession();
      setWalletSession(sess);
      // Session vanished (signed out in another tab): back to login.
      if (!sess) {
        window.location.replace("/login");
      }
    };
    window.addEventListener("neardesk_wallet_change", syncWallet);
    return () => window.removeEventListener("neardesk_wallet_change", syncWallet);
  }, []);

  const NAV_ITEMS: Array<{ id: DeskMainView; label: string; icon: React.FC<{ className?: string }> }> = [
    // Fleet first: remote agents you own are the entry, not a chain hub.
    { id: "fleet", label: "Fleet", icon: Radio },
    { id: "chat", label: "Chat", icon: MessageSquare },
    { id: "machine", label: "Machine", icon: Terminal },
    { id: "board", label: "Board", icon: Cpu },
    { id: "library", label: "Library", icon: BookOpen },
    { id: "chain", label: "Chain", icon: ShieldCheck },
  ];

  // Boot loader while the cookie session is verified and the desk hydrates.
  if (isBooting || bootError) {
    return (
      <BootScreen
        message={bootError ? "Session service unreachable" : "Restoring operator session..."}
        hint={
          bootError ||
          "Reading the signed HttpOnly session cookie from this browser"
        }
      />
    );
  }

  return (
    <div className="flex h-screen w-screen bg-[#090A0D] text-[#EDEDEF] overflow-hidden font-sans">
      {/* 1. Left Operator Navigation Rail */}
      <aside
        aria-label="Operator Navigation Rail"
        className="w-14 bg-[#0A0C0F] border-r border-[#1A1D24] flex flex-col items-center py-3 justify-between select-none z-30 shrink-0"
      >
        {/* Brand Logo & Back to Home */}
        <div className="flex flex-col items-center gap-3">
          <Link
            href="/"
            title="NearDesk Home Presentation"
            className="w-11 h-11 flex items-center justify-center opacity-90 hover:opacity-100 hover:scale-105 transition"
          >
            <img
              src="/logos/logo-symbol-color-dark.png"
              alt="NearDesk Logo"
              className="w-full h-full object-contain"
            />
          </Link>

          <div className="w-6 h-[1px] bg-[#1E222A]" />

          {/* Navigation Items */}
          <nav className="flex flex-col gap-1.5" aria-label="Main Views">
            {NAV_ITEMS.map((item) => {
              const IconComp = item.icon;
              const isActive = effectiveView === item.id;
              // Without a board under this account the rest of the desk is
              // disabled: the fleet stays open, it is the way out.
              const isLocked = deskLocked && item.id !== "fleet";
              return (
                <button
                  key={item.id}
                  onClick={() => {
                    if (!isLocked) setActiveView(item.id);
                  }}
                  disabled={isLocked}
                  aria-disabled={isLocked || undefined}
                  title={
                    isLocked
                      ? "Pair a board first: the desk needs one board registered under your account."
                      : item.label
                  }
                  aria-label={item.label}
                  aria-current={isActive ? "page" : undefined}
                  className={`w-9 h-9 rounded flex items-center justify-center transition-colors ${
                    isLocked
                      ? "text-[#2C313B] cursor-not-allowed border border-transparent"
                      : isActive
                      ? "bg-[#16191F] text-[#00EC97] border border-[#232833] shadow-sm"
                      : "text-[#6B7280] hover:text-[#EDEDEF] hover:bg-[#121419]"
                  }`}
                >
                  <IconComp className="w-4 h-4" />
                </button>
              );
            })}
          </nav>
        </div>

        {/* Rail Bottom Status & Setup */}
        <div className="flex flex-col items-center gap-2">
          <button
            onClick={() => setIsOnboardingOpen(true)}
            title="Hardware Pairing & Discovery"
            className="w-8 h-8 rounded flex items-center justify-center text-[#6B7280] hover:text-[#EDEDEF] hover:bg-[#121419] transition-colors"
          >
            <SlidersHorizontal className="w-3.5 h-3.5" />
          </button>

          <div
            className={`w-2 h-2 rounded-full ${
              linkState === "online"
                ? "bg-[#00EC97]"
                : linkState === "offline"
                ? "bg-amber-400"
                : "bg-[#3A404F]"
            }`}
            title={
              linkState === "online"
                ? "Desk API reachable"
                : linkState === "offline"
                ? "Desk API unreachable - operator session kept"
                : "Checking desk API"
            }
          />
        </div>
      </aside>

      {/* 2. Main Workspace Layout */}
      <div className="flex-1 flex flex-col min-w-0 h-full overflow-hidden">
        {/* Top Header */}
        <DeskHeader
          telemetry={telemetry}
          budget={budget}
          account={account}
          walletSession={walletSession}
          pendingApprovalsCount={approvals.length}
          onOpenApprovals={() => setIsApprovalOpen(true)}
          onOpenOnboarding={() => setIsOnboardingOpen(true)}
          onOpenWalletLogin={() => {
            router.push("/login");
          }}
          onDisconnectWallet={() => {
            void disconnectAndRedirectToLogin();
          }}
        />

        {/* Offline notice: the desk and the session stay up, the edge link does not */}
        {linkState === "offline" && (
          <div className="flex items-center gap-2 px-3.5 py-1.5 bg-amber-500/10 border-b border-amber-500/20 text-[11px] text-amber-300 font-mono">
            <WifiOff className="w-3.5 h-3.5 shrink-0" />
            <span>
              Desk API unreachable. Your operator session is still valid; live telemetry and
              device actions resume when the connection returns.
            </span>
          </div>
        )}

        {/* The registry could not be read: that is not an empty registry. */}
        {registryState === "unreadable" && (
          <div className="flex items-center gap-2 px-3.5 py-1.5 bg-amber-500/10 border-b border-amber-500/20 text-[11px] text-amber-300 font-mono">
            <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
            <span>
              The hardware registry could not be read from the chain, so the desk cannot confirm
              which boards you own. It stays open, but nothing here is a fact until the chain
              answers.
            </span>
          </div>
        )}

        {/* The hardware gate: operators need a registered board; evaluators need a demo board. */}
        {deskLocked && (
          <div className="flex items-center gap-2.5 px-3.5 py-2 bg-[#0E1512] border-b border-[#00EC97]/30 text-[11px] text-[#EDEDEF] font-mono">
            <CircleSlash className="w-3.5 h-3.5 shrink-0 text-[#00EC97]" />
            <span className="flex-1">
              {isJudge ? (
                <>
                  No board is open to visitors right now. The owner opens one from Fleet before this
                  door has hardware to show.
                </>
              ) : (
                <>
                  No board is registered under{" "}
                  <span className="text-[#00EC97]">
                    {fleetRegistry?.operator.slice(0, 12)}...
                  </span>{" "}
                  on the chain. The desk stays locked until you pair one: there is no hardware to act
                  on yet.
                </>
              )}
            </span>
            {!isJudge && (
              <button
                onClick={() => setIsOnboardingOpen(true)}
                className="px-2.5 py-1 bg-[#00EC97] hover:bg-[#00FFA3] text-[#08090B] font-semibold rounded text-[10px] uppercase tracking-wider transition-colors shrink-0"
              >
                Pair a board
              </button>
            )}
          </div>
        )}

        {/* Micro Telemetry Status Bar */}
        <TelemetryBar telemetry={telemetry} network={walletSession?.network === "mainnet" || (!walletSession && DEFAULT_NETWORK === "mainnet") ? "mainnet" : "testnet"} />

        {/* Active View Container */}
        <div className="flex-1 min-h-0 p-3.5 overflow-hidden">
          {/* VIEW 1: CHAT + QUICK CONTEXT DOCK */}
          {effectiveView === "chat" && (
            <main className="h-full grid grid-cols-1 lg:grid-cols-12 gap-3.5 min-h-0">
              {/* Left / Primary Console: Chat with Nova */}
              <section className="lg:col-span-7 h-full flex flex-col min-h-0">
                <ChatStream
                  onBudgetUpdate={refreshState}
                  onApprovalUpdate={refreshState}
                  pendingApprovalsCount={approvals.length}
                  onOpenApprovals={() => setIsApprovalOpen(true)}
                />
              </section>

              {/* Right / Secondary Control Dock */}
              <section className="lg:col-span-5 h-full flex flex-col gap-2.5 min-h-0">
                {/* Segmented Control Header */}
                <div
                  role="tablist"
                  aria-label="Agent Capabilities"
                  className="grid grid-cols-5 gap-1 p-1 bg-[#101216] border border-[#1E222A] rounded text-[10px] font-mono select-none"
                >
                  <button
                    role="tab"
                    aria-selected={activeRightTab === "chain_intents"}
                    onClick={() => setActiveRightTab("chain_intents")}
                    className={`flex items-center justify-center gap-1 py-1.5 rounded transition-colors ${
                      activeRightTab === "chain_intents"
                        ? "bg-[#16191F] text-[#00EC97] font-medium border border-[#232833]"
                        : "text-[#6B7280] hover:text-[#9CA3AF]"
                    }`}
                  >
                    <KeyRound className="w-3 h-3" />
                    <span>Chains</span>
                  </button>

                  <button
                    role="tab"
                    aria-selected={activeRightTab === "security_fencing"}
                    onClick={() => setActiveRightTab("security_fencing")}
                    className={`flex items-center justify-center gap-1 py-1.5 rounded transition-colors ${
                      activeRightTab === "security_fencing"
                        ? "bg-[#16191F] text-[#00EC97] font-medium border border-[#232833]"
                        : "text-[#6B7280] hover:text-[#9CA3AF]"
                    }`}
                  >
                    <ShieldCheck className="w-3 h-3" />
                    <span>Fencing</span>
                  </button>

                  <button
                    role="tab"
                    aria-selected={activeRightTab === "audit_trail"}
                    onClick={() => setActiveRightTab("audit_trail")}
                    className={`flex items-center justify-center gap-1 py-1.5 rounded transition-colors ${
                      activeRightTab === "audit_trail"
                        ? "bg-[#16191F] text-[#00EC97] font-medium border border-[#232833]"
                        : "text-[#6B7280] hover:text-[#9CA3AF]"
                    }`}
                  >
                    <History className="w-3 h-3" />
                    <span>Audit</span>
                  </button>

                  <button
                    role="tab"
                    aria-selected={activeRightTab === "agent_economy"}
                    onClick={() => setActiveRightTab("agent_economy")}
                    className={`flex items-center justify-center gap-1 py-1.5 rounded transition-colors ${
                      activeRightTab === "agent_economy"
                        ? "bg-[#16191F] text-[#00EC97] font-medium border border-[#232833]"
                        : "text-[#6B7280] hover:text-[#9CA3AF]"
                    }`}
                  >
                    <Coins className="w-3 h-3" />
                    <span>Revenue</span>
                  </button>

                  <button
                    role="tab"
                    aria-selected={activeRightTab === "did_identity"}
                    onClick={() => setActiveRightTab("did_identity")}
                    className={`flex items-center justify-center gap-1 py-1.5 rounded transition-colors ${
                      activeRightTab === "did_identity"
                        ? "bg-[#16191F] text-[#00EC97] font-medium border border-[#232833]"
                        : "text-[#6B7280] hover:text-[#9CA3AF]"
                    }`}
                  >
                    <Fingerprint className="w-3 h-3" />
                    <span>DID</span>
                  </button>
                </div>

                {/* Dock Panels */}
                <div className="flex-1 overflow-y-auto pr-0.5 flex flex-col gap-2.5 min-h-0">
                  {activeRightTab === "chain_intents" && (
                    <>
                      <ChainSignaturesCard />
                      <IntentSwapCard />
                    </>
                  )}

                  {activeRightTab === "security_fencing" && (
                    <>
                      <AgentFencingCard />
                      <ChainSignaturesCard />
                    </>
                  )}

                  {activeRightTab === "audit_trail" && <AuditTrailCard />}

                  {activeRightTab === "agent_economy" && <AgentEconomyCard />}

                  {activeRightTab === "did_identity" && <AgentDIDCard />}
                </div>
              </section>
            </main>
          )}

          {/* VIEW 2: MACHINE (FILES, TERMINAL, BROWSER, JOBS) */}
          {effectiveView === "machine" && <MachineView />}

          {/* VIEW 3: BOARD DASHBOARD (TEGRASTATS, SMP CORES, GPU, THERMALS, PROCESSES) */}
          {effectiveView === "board" && <BoardDashboard />}

          {/* Chain tools (wallets, DID, swaps) — infra, not the product thesis */}
          {effectiveView === "chain" && <NEARSovereignHub />}

          {/* VIEW 5: FLEET MANAGER (REGISTRY + DISCOVERY, USB GADGET, LAN, EMULATORS) */}
          {effectiveView === "fleet" && (
            <FleetPane
              onOpenPairing={() => setIsOnboardingOpen(true)}
              account={account}
              registry={fleetRegistry}
              isJudge={isJudge}
              onFleetChanged={() => {
                void refreshState();
              }}
            />
          )}

          {/* VIEW 6: LIBRARY & SOVEREIGN VAULT (MEMORY & SECRETS) */}
          {effectiveView === "library" && <LibraryPane />}
        </div>

        {/* Global Terminal Drawer (Expandable anytime).
            It drives the board, so it only exists when there is a board. */}
        {!deskLocked && <TerminalDrawer onCommandSubmitted={refreshState} />}

        {/* Approval Queue Modal */}
        <ApprovalModal
          isOpen={isApprovalOpen}
          onClose={() => setIsApprovalOpen(false)}
          requests={approvals}
          onRefresh={refreshState}
        />

        {/* Hardware Discovery & Onboarding Wizard */}
        <OnboardingWizard
          isOpen={isOnboardingOpen}
          onClose={() => setIsOnboardingOpen(false)}
          account={account}
          onPairingComplete={refreshState}
        />

        {/* Web3 NEAR Wallet Login Modal */}
        <WalletLoginModal
          isOpen={isWalletModalOpen}
          onClose={() => setIsWalletModalOpen(false)}
          onSuccess={() => {
            refreshState();
          }}
        />
      </div>
    </div>
  );
}
