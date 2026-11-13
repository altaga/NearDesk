/**
 * NEAR RPC access with provider fallback.
 *
 * The public endpoints run by NEAR itself (rpc.testnet.near.org / rpc.mainnet.near.org) are being
 * retired: they now answer HTTP 429 or "this endpoint is deprecated". Sign-in, the registry and
 * balances all depend on the chain, so no single provider may be a point of failure: calls go to
 * FastNear first and fall back to the others. An explicit NEAR_RPC_URL (server) is tried first.
 *
 * A JSON-RPC *error* that is a real answer (UNKNOWN_ACCOUNT, a trapped contract) is returned as is;
 * only transport failures, throttling and deprecation notices move on to the next provider.
 */

export type NearNetwork = "testnet" | "mainnet";

/** The network this deployment lives on (set once per deployment; the person never picks it). */
export const DEFAULT_NETWORK: NearNetwork = process.env.NEXT_PUBLIC_NEAR_NETWORK === "mainnet" ? "mainnet" : "testnet";

const PROVIDERS: Record<NearNetwork, string[]> = {
  testnet: ["https://rpc.testnet.fastnear.com", "https://test.rpc.fastnear.com", "https://rpc.testnet.near.org"],
  mainnet: ["https://rpc.mainnet.fastnear.com", "https://free.rpc.fastnear.com", "https://rpc.mainnet.near.org"],
};

export function rpcUrls(network: NearNetwork): string[] {
  const override = typeof process !== "undefined" ? (process.env?.NEAR_RPC_URL || "").trim() : "";
  const list = PROVIDERS[network === "mainnet" ? "mainnet" : "testnet"];
  return override ? [override, ...list.filter((u) => u !== override)] : list;
}

export function primaryRpcHost(network: NearNetwork): string {
  return new URL(PROVIDERS[network === "mainnet" ? "mainnet" : "testnet"][0]).host;
}

export async function rpcCall(
  network: NearNetwork,
  payload: Record<string, unknown>,
  timeoutMs = 8000
): Promise<any | null> {
  for (const url of rpcUrls(network)) {
    try {
      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        cache: "no-store",
        signal: AbortSignal.timeout(timeoutMs),
      });
      if (!res.ok) continue; // 429 / 5xx: this provider is throttling or down
      const data = await res.json();
      const message = String(data?.error?.message || data?.error?.cause?.name || "");
      if (/deprecated|retired/i.test(message)) continue;
      return data;
    } catch {
      /* try the next provider */
    }
  }
  return null;
}
