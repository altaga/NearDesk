"use client";

import React from "react";
import { TelemetryData } from "../lib/types";
import { primaryRpcHost, DEFAULT_NETWORK } from "../lib/rpc";

interface TelemetryBarProps {
  telemetry: TelemetryData | null;
  /** The NEAR network of the operator session: the RPC shown must be the one in use. */
  network?: "testnet" | "mainnet";
}

export const TelemetryBar: React.FC<TelemetryBarProps> = ({ telemetry, network = DEFAULT_NETWORK }) => {
  // No telemetry means the board did not report, not that it is idle: a "0%"
  // would read as a measurement that was never taken.
  const known = telemetry !== null;
  const cpu = known ? `${telemetry!.cpu_percent.toFixed(0)}%` : "—";
  const ram = known
    ? `${(telemetry!.memory.used_mb / 1024).toFixed(1)} GB (${telemetry!.memory.percent}%)`
    : "—";
  const gpu = known && telemetry!.gpu.load_percent != null ? `${telemetry!.gpu.load_percent.toFixed(0)}%` : "—";
  const temp = known && telemetry!.gpu.temperature_c != null ? `${telemetry!.gpu.temperature_c.toFixed(0)}°C` : "—";
  const watts = known && telemetry!.gpu.power_watts != null ? `${telemetry!.gpu.power_watts.toFixed(1)}W` : "—";

  return (
    <div
      className="h-6 w-full bg-[#07080A] border-b border-[#14161C] px-5 flex items-center justify-between text-[10px] font-mono text-[#686F7E] select-none"
      title={known ? undefined : "The board did not report telemetry."}
    >
      <div className="flex items-center gap-3">
        <span>
          CPU <b className="text-[#EDEDEF] font-normal">{cpu}</b>
        </span>
        <span className="text-[#20242D]">·</span>
        <span>
          RAM <b className="text-[#EDEDEF] font-normal">{ram}</b>
        </span>
        <span className="text-[#20242D]">·</span>
        <span>
          GPU <b className="text-[#00EC97] font-normal">{gpu}</b>
        </span>
        <span className="text-[#20242D]">·</span>
        <span>
          TEMP <b className="text-[#EDEDEF] font-normal">{temp}</b>
        </span>
        <span className="text-[#20242D]">·</span>
        <span>
          PWR <b className="text-[#EDEDEF] font-normal">{watts}</b>
        </span>
      </div>

      <div className="hidden sm:flex items-center gap-2 text-[#565C6B]">
        {network === "mainnet" && <span>RPC {primaryRpcHost(network)}</span>}
        <span className="w-1 h-1 rounded-full bg-[#00EC97]/80" />
      </div>
    </div>
  );
};
