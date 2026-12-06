"use client";

import React, { useState, useEffect } from "react";
import { Radio, RefreshCw, Plus, Shield, Cpu, Boxes, CircleSlash } from "lucide-react";
import {
  discoverNodes,
  fetchPairingStatus,
  fetchCloudDevices,
  setCloudDeviceDemo,
  fetchMyBudget,
  CloudDevice,
} from "../../lib/api";
import {
  DiscoveredNode,
  BoardPairingStatus,
  NearAccountStatus,
  FleetRegistry,
} from "../../lib/types";

interface FleetPaneProps {
  onOpenPairing: () => void;
  account: NearAccountStatus | null;
  registry: FleetRegistry | null;
  isJudge?: boolean;
  onFleetChanged?: () => void;
}

export const FleetPane: React.FC<FleetPaneProps> = ({
  onOpenPairing,
  account,
  registry,
  isJudge = false,
  onFleetChanged,
}) => {
  const [nodes, setNodes] = useState<DiscoveredNode[]>([]);
  const [pairingStatus, setPairingStatus] = useState<BoardPairingStatus | null>(null);
  const [cloudDevices, setCloudDevices] = useState<CloudDevice[]>([]);
  const [demoBusy, setDemoBusy] = useState<string | null>(null);
  // Only a desk administrator may open a board to evaluators (the cloud enforces it).
  const [isAdmin, setIsAdmin] = useState(false);
  const [loading, setLoading] = useState<boolean>(false);

  // Only boards that answered AND are not already in the registry (a claimed board is not "discovered" again).
  const registered = (n: DiscoveredNode) => !!registry?.boards.some((b) => (n.board_id && b.board_id === n.board_id) || b.endpoint === n.url);
  const unregistered = nodes.filter((n) => n.reachable && !registered(n));

  const loadFleet = async () => {
    setLoading(true);
    const [discovered, status, devices] = await Promise.all([
      discoverNodes(),
      fetchPairingStatus(),
      fetchCloudDevices(),
    ]);
    setNodes(discovered);
    if (status) setPairingStatus(status);
    setCloudDevices(devices);
    setLoading(false);
  };

  const toggleDemo = async (deviceId: string, enabled: boolean, kind: "demo" | "sandbox" = "demo") => {
    setDemoBusy(deviceId);
    const result = await setCloudDeviceDemo(deviceId, enabled, kind);
    setDemoBusy(null);
    if (!result.ok) {
      window.alert(result.error);
      return;
    }
    await loadFleet();
    onFleetChanged?.();
  };

  useEffect(() => {
    fetchMyBudget().then((mine) => setIsAdmin(!!mine?.unmetered));
  }, [account]);

  useEffect(() => {
    loadFleet();
    const interval = setInterval(loadFleet, 6000);
    return () => clearInterval(interval);
  }, []);

  const boards = registry?.boards ?? [];
  const isEmpty = registry !== null && !registry.chain_error && boards.length === 0;
  const chainUnreachable = registry?.chain_error === true;

  return (
    <div className="flex-1 bg-[#101216] border border-[#1E222A] rounded p-4 flex flex-col gap-3.5 h-full min-h-0 font-mono">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-[#1A1D24] pb-3">
        <div className="flex items-center gap-2.5">
          <Radio className="w-4 h-4 text-[#00EC97]" />
          <div>
            <h2 className="text-xs font-semibold uppercase tracking-wider text-[#EDEDEF]">
              Remote agent fleet
            </h2>
            <p className="text-[10px] text-[#7E8492]">
              {chainUnreachable
                ? "The registry could not be read from the chain"
                : registry
                ? `Operator ${registry.operator.slice(0, 8)}… — ${boards.length} agent board${
                    boards.length === 1 ? "" : "s"
                  } (outbound relay link)`
                : "Loading your agent fleet…"}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={loadFleet}
            aria-label="Refresh fleet"
            className="p-1.5 text-[#7E8492] hover:text-[#00EC97] bg-[#14171E] rounded border border-[#1E222A] transition-colors"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          </button>
          {!isJudge && (
            <button
              onClick={onOpenPairing}
              className="px-3 py-1.5 bg-[#00EC97] hover:bg-[#00FFA3] text-[#08090B] font-semibold text-xs rounded flex items-center gap-1.5 transition-colors min-h-11"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>Pair board</span>
            </button>
          )}
        </div>
      </div>

      {/* Five UX states: loading / error / empty / success (+ partial via RELAY DOWN on cards) */}
      {registry === null && !chainUnreachable ? (
        <div className="flex-1 flex flex-col gap-3 pt-2" aria-busy="true" aria-label="Loading fleet">
          {[0, 1].map((i) => (
            <div key={i} className="h-24 rounded border border-[#1A1D24] bg-[#0A0C0F] animate-pulse" />
          ))}
        </div>
      ) : chainUnreachable ? (
        <div className="flex-1 flex flex-col items-center justify-center gap-4 text-center">
          <div className="w-14 h-14 rounded-xl bg-[#0A0C0F] border border-[#1E222A] flex items-center justify-center">
            <CircleSlash className="w-6 h-6 text-amber-400" />
          </div>
          <div className="flex flex-col gap-1.5 max-w-md">
            <h3 className="text-sm font-semibold text-[#EDEDEF]">
              The registry could not be read
            </h3>
            <p className="text-[11px] text-[#7E8492] leading-relaxed font-sans">
              Your hardware registry lives in a NEAR contract. The chain did not answer, so the
              desk cannot tell whether you have boards registered. That is not the same as
              having none.
            </p>
            {registry?.detail ? (
              <p className="text-[10px] text-[#555C6E] font-mono break-words">
                {registry.detail}
              </p>
            ) : null}
          </div>
          <button
            onClick={loadFleet}
            className="px-4 py-2.5 border border-[#00EC97]/40 text-[#00EC97] hover:bg-[#00EC97]/10 font-semibold text-xs rounded flex items-center gap-2 transition-colors"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            <span>Read the chain again</span>
          </button>
        </div>
      ) : /* EMPTY REGISTRY: the only move is to pair hardware */ isEmpty ? (
        <div className="flex-1 flex flex-col items-center justify-center gap-4 text-center">
          <div className="w-14 h-14 rounded-xl bg-[#0A0C0F] border border-[#1E222A] flex items-center justify-center">
            <CircleSlash className="w-6 h-6 text-amber-400" />
          </div>
          <div className="flex flex-col gap-1.5 max-w-md">
            <h3 className="text-sm font-semibold text-[#EDEDEF]">
              No remote agents paired yet
            </h3>
            <p className="text-[11px] text-[#7E8492] leading-relaxed font-sans">
              No boards are registered under{" "}
              <span className="text-[#00EC97] font-mono">
                {registry?.operator.slice(0, 12)}…
              </span>
              . Pair one nearby: after claim it only dials out to the cloud relay, and the desk
              reaches its agent from anywhere.
            </p>
          </div>
          <button
            onClick={onOpenPairing}
            className="px-4 py-2.5 bg-[#00EC97] hover:bg-[#00FFA3] text-[#08090B] font-semibold text-xs rounded flex items-center gap-2 transition-colors"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>Pair a board</span>
          </button>
        </div>
      ) : (
        <>
          {/* Registered hardware */}
          <div className="flex flex-col gap-2">
            <div className="flex items-center gap-2 text-[10px] uppercase tracking-wider text-[#6B7280]">
              <Boxes className="w-3 h-3" />
              <span>Paired agents</span>
              <span className="text-[#3A404F]">|</span>
              <span className="text-[#00EC97] normal-case">{boards.length}</span>
            </div>

            {boards.length === 0 ? (
              <p className="text-[11px] text-[#6B7280] font-sans">
                Reading your fleet registry…
              </p>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {boards.map((board) => {
                  const shortDid = board.declaration_pubkey
                    ? `did:near:${board.declaration_pubkey.slice(0, 8)}…${board.declaration_pubkey.slice(-4)}`
                    : null;
                  const cloud = cloudDevices.find(
                    (d) => d.board_id === board.board_id || d.name === board.board_id
                  );
                  return (
                  <div
                    key={board.board_id}
                    className="bg-[#0A0C0F] border border-[#00EC97]/40 rounded p-3 flex flex-col gap-2.5"
                  >
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2 min-w-0">
                        <div
                          className={`w-2 h-2 rounded-full shrink-0 ${
                            board.connected ? "bg-[#00EC97]" : "bg-neutral-600"
                          }`}
                        />
                        <span className="text-xs font-semibold text-[#EDEDEF] truncate">
                          {board.board_id}
                        </span>
                      </div>
                      <span
                        className={`text-[9px] font-mono px-2 py-0.5 rounded border uppercase shrink-0 ${
                          board.connected
                            ? "bg-[#0E1512] text-[#00EC97] border-[#00EC97]/30"
                            : "bg-[#14161C] text-[#6B7280] border-[#1E222A]"
                        }`}
                        title={
                          board.connected
                            ? "Board has an active outbound WebSocket to the cloud relay"
                            : "Waiting for the board to dial /v1/agent/connect"
                        }
                      >
                        {board.connected ? "RELAY UP" : "RELAY DOWN"}
                      </span>
                    </div>

                    <div className="flex flex-col gap-1 text-[10px] text-[#7E8492] bg-[#0E1015] p-2 rounded border border-[#16181F]">
                      {shortDid ? (
                        <div className="flex items-center justify-between gap-2">
                          <span>Agent DID:</span>
                          <span className="text-[#EDEDEF] font-mono truncate" title={`did:near:${board.declaration_pubkey}`}>
                            {shortDid}
                          </span>
                        </div>
                      ) : null}
                      <div className="flex items-center justify-between">
                        <span>Hardware:</span>
                        <span className="text-[#00EC97]">{board.hardware_type}</span>
                      </div>
                      <div className="flex items-center justify-between">
                        <span>Path:</span>
                        <span className="text-[#9CA3AF]">
                          {board.connected ? "outbound cloud relay" : "no outbound link yet"}
                        </span>
                      </div>
                      {board.endpoint ? (
                        <div className="flex items-center justify-between gap-2">
                          <span>Setup endpoint:</span>
                          <span className="text-[#555C6E] truncate">{board.endpoint}</span>
                        </div>
                      ) : null}
                    </div>

                    <div className="flex items-center justify-between text-[10px] text-[#555C6E] gap-2">
                      <span className="flex items-center gap-1 min-w-0">
                        <Shield
                          className={`w-2.5 h-2.5 shrink-0 ${
                            board.declaration_verified ? "text-[#00EC97]" : "text-amber-400"
                          }`}
                        />
                        <span className="truncate">
                          {board.declaration_verified
                            ? "Owner↔board link verified"
                            : board.on_chain_registration === "unsigned"
                            ? "Unsigned: no station key available"
                            : registry?.source === "cloud_devices"
                            ? "Reached via cloud relay"
                            : "Declaration not signed"}
                        </span>
                      </span>
                      {!isJudge && isAdmin && cloud && (
                        <button
                          type="button"
                          disabled={demoBusy === cloud.id}
                          onClick={() => void toggleDemo(cloud.id, !cloud.demo)}
                          className={`shrink-0 px-2 py-1 rounded border text-[9px] uppercase tracking-wider font-semibold min-h-8 ${
                            cloud.demo
                              ? "border-[#00EC97]/40 text-[#00EC97] bg-[#0E1512]"
                              : "border-[#2A2F3A] text-[#9CA3AF] hover:text-[#EDEDEF]"
                          }`}
                          title="Open this board to the read-only /judging evaluator door"
                        >
                          {demoBusy === cloud.id
                            ? "…"
                            : cloud.demo
                            ? "Demo ON"
                            : "Open to judging"}
                        </button>
                      )}
                      {!isJudge && isAdmin && cloud && (
                        <button
                          type="button"
                          disabled={demoBusy === cloud.id}
                          onClick={() => void toggleDemo(cloud.id, !cloud.sandbox, "sandbox")}
                          className={`shrink-0 px-2 py-1 rounded border text-[9px] uppercase tracking-wider font-semibold min-h-8 ${
                            cloud.sandbox
                              ? "border-[#00EC97]/40 text-[#00EC97] bg-[#0E1512]"
                              : "border-[#2A2F3A] text-[#9CA3AF] hover:text-[#EDEDEF]"
                          }`}
                          title="Use this throwaway board for the /judges sandbox desk (full access, no funds, no secrets)"
                        >
                          {demoBusy === cloud.id ? "…" : cloud.sandbox ? "Sandbox ON" : "Judges sandbox"}
                        </button>
                      )}
                    </div>
                  </div>
                  );
                })}
              </div>
            )}
          </div>

          {/* Discovery: boards that are reachable but not registered yet */}
          <div className="flex flex-col gap-2 flex-1 min-h-0">
            <div className="flex items-center gap-2 text-[10px] uppercase tracking-wider text-[#6B7280]">
              <Cpu className="w-3 h-3" />
              <span>Discovered endpoints</span>
              <span className="text-[#3A404F]">|</span>
              <span className="normal-case">not registered</span>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 overflow-y-auto pr-0.5">
              {unregistered.length === 0 && (
                <div className="text-[11px] text-[#555C6E] font-mono col-span-full py-2">No other boards found nearby.</div>
              )}
              {unregistered.map((node, idx) => (
                <div
                  key={idx}
                  className={`border rounded p-2.5 flex items-center justify-between transition-colors ${
                    node.reachable
                      ? "bg-[#0A0C0F] border-[#00EC97]/30"
                      : "bg-[#090A0D] border-[#1A1D24] opacity-75"
                  }`}
                >
                  <div className="flex items-center gap-2.5 min-w-0">
                    <div
                      className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                        node.reachable ? "bg-[#00EC97]" : "bg-neutral-600"
                      }`}
                    />
                    <div className="flex flex-col min-w-0">
                      <span className="text-[11px] font-medium text-[#EDEDEF] truncate">
                        {node.label}
                      </span>
                      <span className="text-[10px] font-mono text-[#6B7280] truncate">
                        {node.url}
                      </span>
                    </div>
                  </div>

                  <span
                    className={`text-[9px] font-mono px-2 py-0.5 rounded border uppercase shrink-0 ${
                      node.reachable
                        ? "bg-[#0E1512] text-[#00EC97] border-[#00EC97]/30"
                        : "bg-[#14161C] text-[#6B7280] border-[#1E222A]"
                    }`}
                  >
                    {node.reachable ? "REACHABLE" : node.status}
                  </span>
                </div>
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  );
};
