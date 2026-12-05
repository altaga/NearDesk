"use client";

import React, { useState, useEffect } from "react";
import Link from "next/link";
import {
  ShieldCheck,
  Radio,
  ArrowRight,
  Lock,
  Zap,
  ExternalLink,
  ChevronRight,
  HardDrive,
  Network,
} from "lucide-react";
import { getStoredWalletSession, WalletSession } from "../lib/wallet";
import { BootScreen } from "../components/BootScreen";

export default function PresentationPage() {
  const [walletSession, setWalletSession] = useState<WalletSession | null>(null);
  const [isScrolled, setIsScrolled] = useState<boolean>(false);
  const [isCheckingSession, setIsCheckingSession] = useState<boolean>(true);

  useEffect(() => {
    setWalletSession(getStoredWalletSession());
    setIsCheckingSession(false);
  }, []);

  useEffect(() => {
    const onScroll = () => setIsScrolled(window.scrollY > 8);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  if (isCheckingSession) {
    return (
      <BootScreen
        message="Restoring operator session..."
        hint="Reading secure storage and verifying wallet credentials"
      />
    );
  }

  return (
    <div className="min-h-screen w-full bg-[#07080A] text-[#EDEDEF] flex flex-col font-sans selection:bg-[#00EC97]/20 selection:text-[#00EC97]">
      <header
        className={`sticky top-0 z-40 w-full border-b transition-all duration-300 ${
          isScrolled
            ? "border-[#1A1E27] bg-[#07080A]/92 shadow-[0_12px_32px_-20px_rgba(0,0,0,1)] backdrop-blur-xl"
            : "border-[#12151C]/80 bg-[#07080A]/70 backdrop-blur-md"
        }`}
      >
        <div className="pointer-events-none absolute inset-x-0 bottom-0 h-px bg-gradient-to-r from-transparent via-[#00EC97]/35 to-transparent" />

        <div className="relative mx-auto grid h-16 max-w-6xl grid-cols-[1fr_auto_1fr] items-center gap-4 px-6">
          <Link href="/" className="group col-start-1 flex items-center gap-2.5 min-w-0 justify-self-start">
            <img
              src="/logos/logo-symbol-color-dark.png"
              alt="NearDesk Logo"
              className="h-[22px] w-[22px] shrink-0 object-contain"
            />
            <span className="flex min-w-0 flex-col leading-none">
              <span className="text-[17px] font-semibold tracking-tight text-[#EDEDEF]">
                Near<span className="text-[#00EC97]">Desk</span>
              </span>
              <span className="mt-[5px] hidden truncate text-[10px] font-medium uppercase tracking-[0.16em] text-[#5F6675] sm:block">
                Remote Agent Desk
              </span>
            </span>
          </Link>

          <div className="col-start-2 hidden justify-self-center lg:block">
            <div className="flex items-center gap-3 rounded-full border border-[#171B23] bg-[#0A0C11]/80 px-4 py-1.5">
              <span className="text-[11px] tracking-tight text-[#7E8492]">Outbound board</span>
              <span className="h-3 w-px bg-[#232833]" />
              <span className="text-[11px] tracking-tight text-[#7E8492]">Cloud relay</span>
              <span className="h-3 w-px bg-[#232833]" />
              <span className="text-[11px] font-medium tracking-tight text-[#00EC97]">
                Approval Gate
              </span>
            </div>
          </div>

          <div className="col-start-3 flex items-center justify-end gap-2.5 justify-self-end">
            {walletSession?.connected ? (
              <Link
                href="/dashboard"
                className="group flex items-center gap-2 rounded-lg bg-[#00EC97] px-4 py-2 text-xs font-semibold text-[#08090C] shadow-[0_8px_24px_-12px_rgba(0,236,151,0.9)] transition-all hover:bg-[#00FFA3]"
              >
                <span>Operator Dashboard</span>
                <ArrowRight className="w-3.5 h-3.5 transition-transform group-hover:translate-x-0.5" />
              </Link>
            ) : (
              <Link
                href="/dashboard"
                className="group flex items-center gap-1.5 rounded-lg bg-[#00EC97] px-4 py-2 text-xs font-semibold text-[#08090C] shadow-[0_8px_24px_-12px_rgba(0,236,151,0.9)] transition-all hover:bg-[#00FFA3]"
              >
                <span>Launch Desk</span>
                <ChevronRight className="w-3.5 h-3.5 transition-transform group-hover:translate-x-0.5" />
              </Link>
            )}
          </div>
        </div>
      </header>

      <section className="relative px-6 pt-16 pb-20 max-w-6xl mx-auto flex flex-col items-center text-center">
        <div className="absolute top-1/3 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[550px] h-[280px] bg-[#00EC97]/5 blur-[120px] pointer-events-none rounded-full" />

        <div className="inline-flex items-center gap-2 px-3 py-1 bg-[#10131A] border border-[#1E232E] rounded-full text-xs font-mono text-[#00EC97] mb-6">
          <Radio className="w-3.5 h-3.5" />
          <span>Remote agents on outbound-only hardware</span>
        </div>

        <h1 className="text-4xl md:text-5xl lg:text-6xl font-semibold tracking-tight text-[#EDEDEF] max-w-3xl leading-[1.12]">
          Run agents on real boards. Operate them from anywhere.
        </h1>

        <p className="mt-5 text-base md:text-lg text-[#858B99] max-w-2xl leading-relaxed">
          Pair a Jetson once. The board dials out to a cloud relay and never opens an inbound port.
          Your desk reaches the agent through that link—shell, files, jobs, chat—with every risky
          action waiting in an Approval Gate.
        </p>

        <div className="mt-8 flex flex-wrap items-center justify-center gap-3.5">
          {walletSession?.connected ? (
            <Link
              href="/dashboard"
              className="px-5 py-2.5 bg-[#00EC97] hover:bg-[#00D687] text-[#08090C] font-semibold text-sm rounded transition-all flex items-center gap-2 shadow-lg shadow-[#00EC97]/10"
            >
              <span>Open Operator Dashboard</span>
              <ArrowRight className="w-4 h-4" />
            </Link>
          ) : (
            <Link
              href="/login"
              className="px-5 py-2.5 bg-[#00EC97] hover:bg-[#00D687] text-[#08090C] font-semibold text-sm rounded transition-all flex items-center gap-2 shadow-lg shadow-[#00EC97]/10"
            >
              <Lock className="w-4 h-4" />
              <span>Sign in & Enter Desk</span>
            </Link>
          )}
        </div>

        <div className="mt-14 w-full grid grid-cols-2 md:grid-cols-4 gap-3 text-left">
          <div className="p-4 bg-[#0B0D11] border border-[#171A21] rounded">
            <span className="text-[10px] font-mono uppercase text-[#6B7280]">Path</span>
            <div className="text-sm font-semibold text-[#EDEDEF] mt-0.5">Desk → Relay → Board</div>
            <p className="text-[11px] text-[#717786] mt-1">Browser never dials the board directly after setup</p>
          </div>

          <div className="p-4 bg-[#0B0D11] border border-[#171A21] rounded">
            <span className="text-[10px] font-mono uppercase text-[#6B7280]">Board posture</span>
            <div className="text-sm font-semibold text-[#EDEDEF] mt-0.5">Outbound-only WebSocket</div>
            <p className="text-[11px] text-[#717786] mt-1">No public IP, VPN, or inbound port required</p>
          </div>

          <div className="p-4 bg-[#0B0D11] border border-[#171A21] rounded">
            <span className="text-[10px] font-mono uppercase text-[#6B7280]">Control</span>
            <div className="text-sm font-semibold text-[#EDEDEF] mt-0.5">Human Approval Gate</div>
            <p className="text-[11px] text-[#717786] mt-1">Commands, file diffs, and spends wait for you</p>
          </div>

          <div className="p-4 bg-[#0B0D11] border border-[#171A21] rounded">
            <span className="text-[10px] font-mono uppercase text-[#6B7280]">Hardware</span>
            <div className="text-sm font-semibold text-[#EDEDEF] mt-0.5">NVIDIA Jetson / emulator</div>
            <p className="text-[11px] text-[#717786] mt-1">Real processes, real telemetry—nothing faked on the desk</p>
          </div>
        </div>
      </section>

      <section className="px-6 py-16 border-t border-[#13161D] bg-[#090B0E]/60">
        <div className="max-w-6xl mx-auto flex flex-col gap-10">
          <div>
            <span className="text-xs font-mono uppercase text-[#00EC97] tracking-wider">
              System Architecture
            </span>
            <h2 className="text-2xl md:text-3xl font-semibold text-[#EDEDEF] mt-1.5 tracking-tight">
              Remote agents first. NEAR as the multichain engine underneath.
            </h2>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
            <div className="p-6 bg-[#0C0E13] border border-[#1B1F28] rounded flex flex-col justify-between">
              <div>
                <div className="w-9 h-9 rounded bg-[#131720] border border-[#212734] flex items-center justify-center text-[#00EC97] mb-4">
                  <Network className="w-4 h-4" />
                </div>
                <h3 className="text-base font-semibold text-[#EDEDEF] tracking-tight">
                  Cloud relay as the only path
                </h3>
                <p className="text-xs text-[#7E8492] mt-2 leading-relaxed">
                  After pairing, every desk call is browser → Vercel → Cloudflare Worker → Durable
                  Object → the board&apos;s own outbound socket. Setup is the only local step; the
                  web never stores a board address for day-to-day work.
                </p>
              </div>
              <div className="mt-5 pt-4 border-t border-[#161A22] text-[11px] font-mono text-[#00EC97]">
                Optional LAN WebRTC is an accel, not the product
              </div>
            </div>

            <div className="p-6 bg-[#0C0E13] border border-[#1B1F28] rounded flex flex-col justify-between">
              <div>
                <div className="w-9 h-9 rounded bg-[#131720] border border-[#212734] flex items-center justify-center text-[#00EC97] mb-4">
                  <ShieldCheck className="w-4 h-4" />
                </div>
                <h3 className="text-base font-semibold text-[#EDEDEF] tracking-tight">
                  Operator owns the board; agent waits
                </h3>
                <p className="text-xs text-[#7E8492] mt-2 leading-relaxed">
                  Only the account that claimed the board can reach it through the cloud. The board
                  re-verifies the signed operator session itself. Shell, existing-file edits, and
                  spends sit in the Approval Gate until you authorize them.
                </p>
              </div>
              <div className="mt-5 pt-4 border-t border-[#161A22] text-[11px] font-mono text-[#00EC97]">
                Fail-closed sessions on web, cloud, and board
              </div>
            </div>

            <div className="p-6 bg-[#0C0E13] border border-[#1B1F28] rounded flex flex-col justify-between">
              <div>
                <div className="w-9 h-9 rounded bg-[#131720] border border-[#212734] flex items-center justify-center text-[#00EC97] mb-4">
                  <Zap className="w-4 h-4" />
                </div>
                <h3 className="text-base font-semibold text-[#EDEDEF] tracking-tight">
                  Agent on the edge, credit in the cloud
                </h3>
                <p className="text-xs text-[#7E8492] mt-2 leading-relaxed">
                  Nova runs tools on the device. AI completions and the credit ledger live in the
                  cloud—boards never hold the AI key. The board sends a tier; the Worker picks the
                  model, charges the account, and returns the completion.
                </p>
              </div>
              <div className="mt-5 pt-4 border-t border-[#161A22] text-[11px] font-mono text-[#00EC97]">
                Light · Smart · Heavy (+ Local when the board has it)
              </div>
            </div>
          </div>
        </div>
      </section>

      <footer className="mt-auto px-6 py-6 border-t border-[#13161D] bg-[#07080A] flex flex-col md:flex-row items-center justify-between gap-3 text-xs text-[#6B7280] font-mono">
        <div className="flex items-center gap-2.5">
          <img
            src="/logos/logo-symbol-color-dark.png"
            alt="NearDesk Logo"
            className="w-4 h-4 object-contain opacity-85"
          />
          <span>NearDesk</span>
          <span>·</span>
          <span>Remote agent desk for edge hardware</span>
        </div>

        <div className="flex items-center gap-4">
          <Link href="/judging" className="hover:text-[#00EC97] transition-colors flex items-center gap-1">
            <HardDrive className="w-3 h-3" />
            <span>Try read-only demo</span>
          </Link>
          <a
            href="https://github.com/altaga/NearDesk"
            target="_blank"
            rel="noopener noreferrer"
            className="hover:text-[#00EC97] transition-colors flex items-center gap-1"
          >
            <span>Source</span>
            <ExternalLink className="w-3 h-3" />
          </a>
        </div>
      </footer>
    </div>
  );
}
