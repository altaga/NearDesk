"use client";

import { p2pClient } from "./webrtc";
import { DEFAULT_NETWORK, rpcCall } from "./rpc";
import { verifyNearSignature } from "./nep413";

export type WalletProvider = "operator_node" | "private_key" | "mynearwallet" | "meteor" | "injected";

export interface WalletSession {
  connected: boolean;
  account_id: string;
  network: "testnet" | "mainnet";
  provider: WalletProvider;
  balance_near: number;
  public_key: string;
  signature: string;
  /** @deprecated Never persist. Auth lives in the HttpOnly `__Host-nd_session` cookie. */
  token?: string;
  role: "operator_owner" | "guest_fenced" | "judge_readonly" | "judge_sandbox";
  fencing_mode: string;
  verified_at: number;
  connected_at: number;
}

const STORAGE_KEY = "neardesk_wallet_session";
const METEOR_KEYSTORE_PREFIX = "_meteor_wallet";

/** In-tab memory only — for cross-origin local board setup. Never persisted. */
let memorySessionToken: string | null = null;

export function setMemorySessionToken(token: string | null): void {
  memorySessionToken = token && token.trim() ? token.trim() : null;
}

export function getMemorySessionToken(): string | null {
  return memorySessionToken;
}

/** Re-fill in-memory Bearer from the HttpOnly cookie for local board setup. */
export async function hydrateMemorySessionToken(): Promise<string | null> {
  if (memorySessionToken) return memorySessionToken;
  try {
    const res = await fetch("/v1/auth/wallet/session", {
      method: "POST",
      credentials: "same-origin",
      headers: { "X-NearDesk-Requested-With": "desk" },
    });
    if (!res.ok) return null;
    const body = await res.json().catch(() => ({}));
    if (typeof body.token === "string" && body.token) {
      setMemorySessionToken(body.token);
      return body.token;
    }
  } catch {
    /* offline or unauthorized */
  }
  return null;
}

/**
 * How long to wait for the wallet extension to answer a sign-in request.
 * Without this the button stays on "Connecting..." forever if the popup is
 * dismissed or the extension bridge is silent.
 */
const SIGNIN_TIMEOUT_MS = 90_000;

/** Gateway statuses that mean "the relay is momentarily down", not "you are wrong". */
const TRANSIENT_STATUSES = [502, 503, 504];

/**
 * POST JSON with retries against a flaky connection.
 *
 * A single failed POST must not throw the operator out of the login: retry a
 * couple of times, and only then report it, saying what actually failed.
 */
async function postJsonWithRetry(
  url: string,
  body: Record<string, unknown>,
  attempts = 3
): Promise<Response> {
  let lastResponse: Response | null = null;
  let lastError: unknown = null;

  for (let attempt = 0; attempt < attempts; attempt++) {
    try {
      const res = await fetch(url, {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-NearDesk-Requested-With": "desk",
        },
        body: JSON.stringify(body),
      });
      if (!TRANSIENT_STATUSES.includes(res.status)) return res;
      lastResponse = res;
      lastError = new Error(`HTTP ${res.status}`);
    } catch (err) {
      lastError = err;
    }
    if (attempt < attempts - 1) {
      await new Promise((r) => setTimeout(r, 800 * (attempt + 1)));
    }
  }

  if (lastResponse) return lastResponse;
  throw lastError instanceof Error
    ? lastError
    : new Error("The desk gateway did not answer.");
}

/**
 * Turn a failed response into an honest message.
 *
 * A service that is momentarily down is not a wrong wallet: say which one it
 * was, so the operator does not go plugging in hardware that is fine.
 */
async function gatewayErrorMessage(res: Response): Promise<string> {
  const payload = await res.json().catch(() => ({}));
  const code = payload?.code || payload?.error?.code;

  if (code === "BOARD_OFFLINE" || code === "board_offline") {
    return "The board agent is offline (no outbound relay link). Your wallet is fine — wait for the board to reconnect, then retry.";
  }
  if (TRANSIENT_STATUSES.includes(res.status)) {
    return `The desk API is temporarily unavailable (HTTP ${res.status}). Your wallet is fine - retry in a few seconds.`;
  }
  return (
    payload?.detail ||
    payload?.error?.message ||
    payload?.error ||
    `Request failed (HTTP ${res.status}).`
  );
}

/** Reject a promise that takes longer than the given window. */
function withTimeout<T>(promise: Promise<T>, ms: number, message: string): Promise<T> {
  return Promise.race([
    promise,
    new Promise<T>((_, reject) =>
      setTimeout(() => reject(new Error(message)), ms)
    ),
  ]);
}

export function getStoredWalletSession(): WalletSession | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (parsed && parsed.account_id && parsed.connected) {
      // Migrate away from any legacy persisted token.
      if (parsed.token) {
        const { token, ...rest } = parsed;
        localStorage.setItem(STORAGE_KEY, JSON.stringify(rest));
        return rest;
      }
      return parsed;
    }
    return null;
  } catch {
    return null;
  }
}

/**
 * Swap in the session the cloud re-issued after pairing a board: the account
 * now owns one, so the session must say so (the board and the cloud trust the
 * signed claim, not the browser). The new token is posted to the BFF so it
 * lands in the HttpOnly cookie—never in localStorage.
 */
export async function applyRefreshedSession(token: string, role: "operator_owner" | "guest_fenced"): Promise<void> {
  // Cookie rotation must not depend on localStorage UI metadata (private mode /
  // cleared storage still need the owner session after pairing).
  setMemorySessionToken(token);
  const res = await fetch("/v1/auth/wallet/session", {
    method: "PUT",
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      "X-NearDesk-Requested-With": "desk",
    },
    body: JSON.stringify({ token }),
  });
  if (!res.ok) {
    throw new Error("Could not rotate the operator session cookie after pairing.");
  }
  const current = getStoredWalletSession();
  if (current) {
    saveWalletSession({ ...current, role });
    return;
  }
  // Rebuild minimal UI metadata from the BFF identity endpoint.
  try {
    const me = await fetch("/v1/auth/wallet/session", {
      credentials: "same-origin",
      cache: "no-store",
    });
    if (me.ok) {
      const identity = (await me.json()) as WalletSessionIdentity;
      restoreWalletSessionFromIdentity({ ...identity, role: role || identity.role });
    }
  } catch {
    /* cookie is rotated; UI can hydrate on next boot */
  }
}

export function saveWalletSession(session: WalletSession): void {
  if (typeof window === "undefined") return;
  // Strip any auth token before persistence (RFC 10017).
  const { token: _drop, ...safe } = session;
  localStorage.setItem(STORAGE_KEY, JSON.stringify(safe));
  window.dispatchEvent(new Event("neardesk_wallet_change"));
}

/** UI metadata the BFF session endpoint exposes (no auth token). */
export type WalletSessionIdentity = {
  account_id?: string;
  public_key?: string;
  role?: string;
  network?: string;
};

/**
 * Rebuild non-sensitive UI session metadata from a valid HttpOnly cookie.
 * Auth remains in the cookie; this only restores what the desk displays locally.
 */
export function restoreWalletSessionFromIdentity(
  identity: WalletSessionIdentity
): WalletSession | null {
  const accountId = identity.account_id?.trim();
  if (!accountId) return null;

  const role: WalletSession["role"] =
    identity.role === "operator_owner"
      ? "operator_owner"
      : identity.role === "judge_readonly"
      ? "judge_readonly"
      : identity.role === "judge_sandbox"
      ? "judge_sandbox"
      : "guest_fenced";

  const network: WalletSession["network"] =
    identity.network === "mainnet" ? "mainnet" : "testnet";

  const session: WalletSession = {
    connected: true,
    account_id: accountId,
    network,
    provider: "meteor",
    balance_near: 0,
    public_key: identity.public_key || "",
    signature: "",
    role,
    fencing_mode: "on_chain_ed25519",
    verified_at: Date.now(),
    connected_at: Date.now(),
  };
  saveWalletSession(session);
  return session;
}

/** Local wipe only — does not clear the HttpOnly session cookie. */
function clearWalletLocalState(): void {
  try {
    localStorage.removeItem(STORAGE_KEY);
  } catch {
    /* storage unavailable (private mode / disabled) */
  }

  try {
    const staleKeys = Object.keys(localStorage).filter((k) =>
      k.startsWith(METEOR_KEYSTORE_PREFIX)
    );
    staleKeys.forEach((k) => localStorage.removeItem(k));
  } catch {
    /* ignore */
  }

  try {
    sessionStorage.clear();
  } catch {
    /* ignore */
  }

  try {
    p2pClient.disconnect();
  } catch {
    /* ignore */
  }

  window.dispatchEvent(new Event("neardesk_wallet_change"));
}

async function deleteSessionCookie(): Promise<void> {
  await fetch("/v1/auth/wallet/session", {
    method: "DELETE",
    credentials: "same-origin",
    headers: { "X-NearDesk-Requested-With": "desk" },
    keepalive: true,
  });
}

/**
 * Wipes every trace of the operator session from the browser:
 * - HttpOnly session cookie (via BFF DELETE)
 * - NearDesk UI session metadata (localStorage)
 * - Meteor Wallet key store entries (localStorage, prefixed)
 * - transient sessionStorage state
 * - active WebRTC P2P data channel
 */
export function clearWalletSession(): void {
  if (typeof window === "undefined") return;
  setMemorySessionToken(null);
  try {
    void deleteSessionCookie();
  } catch {
    /* ignore */
  }
  clearWalletLocalState();
}

/** Sign-out with awaited cookie clear (use before redirect). */
export async function clearWalletSessionAsync(): Promise<void> {
  if (typeof window === "undefined") return;
  setMemorySessionToken(null);
  try {
    await deleteSessionCookie();
  } catch {
    /* still wipe local UI state */
  }
  clearWalletLocalState();
}

/**
 * Full sign-out: await cookie clear, then leave the desk for the login page.
 */
export async function disconnectAndRedirectToLogin(): Promise<void> {
  if (typeof window === "undefined") return;
  await clearWalletSessionAsync();
  window.location.replace("/login");
}

export async function queryNearAccountBalance(
  accountId: string,
  network: "testnet" | "mainnet" = DEFAULT_NETWORK
): Promise<{ exists: boolean; balance_near: number }> {
  try {
    const data = await rpcCall(network, {
      jsonrpc: "2.0",
      id: "neardesk-wallet-check",
      method: "query",
      params: { request_type: "view_account", finality: "optimistic", account_id: accountId },
    });
    if (!data) return { exists: false, balance_near: 0 };
    if (data.error || !data.result) {
      return { exists: false, balance_near: 0 };
    }

    const amountYocto = BigInt(data.result.amount || "0");
    const nearWhole = Number(amountYocto / BigInt("10000000000000000000000")) / 100;
    return { exists: true, balance_near: nearWhole };
  } catch {
    return { exists: false, balance_near: 0 };
  }
}

/**
 * Check whether Meteor Wallet extension is installed in the browser.
 * The Meteor Wallet extension injects:
 * - window.meteorCom (direct extension communication bridge)
 * - window.meteorComV2
 * - window.meteorWallet
 * - window.near (or window.meteor)
 */
export function isMeteorInstalled(): boolean {
  if (typeof window === "undefined") return false;
  const win = window as any;
  return Boolean(
    win.meteorCom ||
    win.meteorComV2 ||
    win.meteorWallet ||
    win.meteor ||
    win.near?.isMeteor ||
    win.near
  );
}

/** Base64 -> bytes, without pulling Buffer into the browser bundle. */
function base64ToBytes(value: string): Uint8Array {
  const binary = atob(value);
  const out = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) out[i] = binary.charCodeAt(i);
  return out;
}

/**
 * The 32 NEP-413 nonce bytes as a plain number array.
 *
 * The extension bridge may carry the request as JSON (chrome extension
 * messaging) or as a structured clone (postMessage). A Uint8Array survives
 * the second but turns into `{"0":1,...}` in the first, and that object form
 * breaks `Buffer.from()` on the wallet side. A plain array is read the same
 * way by `Buffer.from()`, `new Uint8Array()` and `Object.values()`.
 */
function signNonceArray(value: string): number[] {
  return Array.from(base64ToBytes(value));
}

export interface WalletChallenge {
  challenge: string;
  nonce: string;
  sign_nonce: string;
  recipient: string;
  timestamp: number;
  tag?: string;
  network?: string;
}

export interface WalletSignature {
  accountId: string;
  publicKey: string;
  signature: string;
  /** Which payload framing the browser verified locally (diagnostics). */
  mode?: string | null;
}

/**
 * Check a signature against the challenge, in the browser.
 *
 * The server is the authority (it is the one that decides), but verifying
 * locally tells us *which* wallet call produced a usable signature: the
 * sign-in popup and the explicit message signature are not the same thing,
 * and only one of them may cover the challenge we issued. Without this check
 * a valid-looking signature gets sent and rejected by the server with a
 * generic "signature does not match" message.
 *
 * Returns the framing that matched (or null), so the server can be told
 * which one the browser used if it disagrees.
 */
async function verifySignatureLocally(
  chal: WalletChallenge,
  publicKey: string,
  signature: string
): Promise<string | null> {
  if (!publicKey || !signature) return null;
  try {
    const check = await verifyNearSignature({
      message: chal.challenge,
      nonceBytes: base64ToBytes(chal.sign_nonce),
      nonceText: chal.sign_nonce,
      recipient: chal.recipient,
      callbackUrls: windowCallbackUrls(),
      publicKey,
      signature,
    });
    return check.valid ? check.mode || "nep413" : null;
  } catch {
    return null;
  }
}

/**
 * Candidate values for the optional `callbackUrl` field of the NEP-413
 * payload. Meteor signs it as `None`; other wallets put the page URL there.
 */
function windowCallbackUrls(): string[] {
  if (typeof window === "undefined") return [];
  const urls = [window.location.origin, window.location.href];
  if (window.location.pathname) {
    urls.push(`${window.location.origin}${window.location.pathname}`);
  }
  return urls.filter(Boolean);
}

/**
 * Which of the account's on-chain access keys signed this message?
 *
 * A wallet may report one public key and sign with another (a session key,
 * for instance). The account's access keys are public, so we can test them
 * all and find the one that actually produced the signature. The server
 * checks the same list on chain, so the key we send is one it will accept.
 */
async function findSigningAccessKey(
  accountId: string,
  chal: WalletChallenge,
  signature: string,
  network: "testnet" | "mainnet"
): Promise<string | null> {
  try {
    const data = await rpcCall(network, {
      jsonrpc: "2.0",
      id: "neardesk-access-keys",
      method: "query",
      params: { request_type: "view_access_key_list", finality: "optimistic", account_id: accountId },
    });
    if (!data) return null;
    const keys: string[] = (data?.result?.keys || [])
      .map((k: { public_key?: string }) => k?.public_key)
      .filter(Boolean);

    for (const key of keys) {
      if (await verifySignatureLocally(chal, key, signature)) return key;
    }
    return null;
  } catch {
    return null;
  }
}

/**
 * Sign an authentication challenge with the wallet's Ed25519 key.
 *
 * NEAR wallets do NOT sign the message bytes: they sign a NEP-413 payload
 *
 *     sha256(message) || nonce(32 bytes) || recipient
 *
 * so the nonce and the recipient have to travel with the request. The server
 * rebuilds exactly that payload and checks it against the public key the
 * wallet reports, and then checks that key against the NEAR chain.
 *
 * Two strategies, in order:
 *  A. one popup: `requestSignIn` with `messageParams` signs the message
 *     during the connection itself,
 *  B. two popups: connect first, then ask for the signature explicitly.
 *
 * Every candidate signature is checked locally against the challenge before
 * being accepted, so a signature that covers something else never reaches
 * the server as if it were the right one.
 */
async function signChallengeWithWallet(
  chal: WalletChallenge,
  sdkWallet: any | null,
  injected: any | null,
  network: "testnet" | "mainnet"
): Promise<WalletSignature> {
  const nonceBytes = base64ToBytes(chal.sign_nonce);
  const messageParams = {
    message: chal.challenge,
    nonce: signNonceArray(chal.sign_nonce),
    recipient: chal.recipient,
  };

  let accountId = "";
  let fallback: { publicKey: string; signature: string; mode: string | null } | null = null;

  // A. Official Meteor SDK, single popup (connect + sign in one go).
  if (sdkWallet?.requestSignIn) {
    try {
      const res = await withTimeout<any>(
        sdkWallet.requestSignIn({ messageParams }),
        SIGNIN_TIMEOUT_MS,
        "Meteor Wallet did not answer the sign-in request. Check the extension popup and approve the connection."
      );
      const payload = res?.payload ?? res;
      accountId = payload?.accountId || payload?.signedMessage?.accountId || "";
      const signed = payload?.signedMessage;
      if (signed?.signature && signed?.publicKey) {
        const mode = await verifySignatureLocally(chal, signed.publicKey, signed.signature);
        if (mode) {
          return {
            accountId: accountId || signed.accountId,
            publicKey: signed.publicKey,
            signature: signed.signature,
            mode,
          };
        }
        // The extension signed something else (or with another key): keep it
        // as a fallback and ask for the challenge to be signed explicitly.
        fallback = { publicKey: signed.publicKey, signature: signed.signature, mode: null };
        console.warn(
          "NearDesk: the sign-in signature does not cover the challenge. Asking the wallet to sign the message explicitly."
        );
      }
    } catch (err) {
      console.warn("Meteor sign-in with message failed, falling back:", err);
    }
  }

  // The account id is needed to ask for an explicit signature.
  if (!accountId && sdkWallet?.requestSignIn) {
    try {
      const res = await withTimeout<any>(
        sdkWallet.requestSignIn({}),
        SIGNIN_TIMEOUT_MS,
        "Meteor Wallet did not answer the sign-in request. Check the extension popup and approve the connection."
      );
      accountId = res?.payload?.accountId || res?.accountId || "";
    } catch (err) {
      console.warn("Meteor sign-in failed:", err);
    }
  }

  if (!accountId && injected) {
    try {
      if (injected.requestSignIn) {
        const res = await injected.requestSignIn({ contractId: "" });
        accountId = res?.accountId || res?.payload?.accountId || "";
      } else if (injected.getAccountId) {
        accountId = await injected.getAccountId();
      } else if (injected.accountId) {
        accountId = injected.accountId;
      }
    } catch (err) {
      console.warn("Injected wallet fallback failed:", err);
    }
  }

  if (!accountId) {
    throw new Error(
      "Please approve the sign-in prompt in your Meteor Wallet extension to continue."
    );
  }

  // B. Explicit signature of the challenge (the canonical NEP-413 call).
  if (sdkWallet?.signMessage) {
    try {
      const res = await withTimeout<any>(
        sdkWallet.signMessage({
          ...messageParams,
          accountIdentifier: { accountId },
        }),
        SIGNIN_TIMEOUT_MS,
        "Meteor Wallet did not answer the signature request. Check the extension popup and approve it."
      );
      const payload = res?.payload ?? res;
      if (payload?.signature && payload?.publicKey) {
        const mode = await verifySignatureLocally(chal, payload.publicKey, payload.signature);
        if (mode) {
          return {
            accountId: payload.accountId || accountId,
            publicKey: payload.publicKey,
            signature: payload.signature,
            mode,
          };
        }
        fallback = { publicKey: payload.publicKey, signature: payload.signature, mode: null };
      }
    } catch (err) {
      console.warn("Meteor signMessage failed:", err);
    }
  }

  // C. Injected extension object (window.meteorWallet / window.near / window.meteor).
  if (injected?.signMessage) {
    try {
      const res = await injected.signMessage({ ...messageParams, accountId });
      const payload = res?.payload ?? res;
      if (payload?.signature) {
        const publicKey = payload.publicKey || payload.public_key || "";
        const mode = await verifySignatureLocally(chal, publicKey, payload.signature);
        if (mode) {
          return {
            accountId: payload.accountId || accountId,
            publicKey,
            signature: payload.signature,
            mode,
          };
        }
        if (publicKey) fallback = { publicKey, signature: payload.signature, mode: null };
      }
    } catch (err) {
      console.warn("Injected signMessage failed:", err);
    }
  }

  if (fallback) {
    // The wallet signed, but not with the key it reported: find the key of
    // this account that actually produced the signature.
    const onChainKey = await findSigningAccessKey(
      accountId,
      chal,
      fallback.signature,
      network
    );
    console.warn(
      `NearDesk: no local framing matched the signature. reportedKey=${fallback.publicKey} onChainKey=${onChainKey || "none"} account=${accountId}`
    );
    return {
      accountId,
      publicKey: onChainKey || fallback.publicKey,
      signature: fallback.signature,
      mode: fallback.mode,
    };
  }

  throw new Error(
    "Your wallet could not sign the NearDesk authentication challenge. Update the Meteor Wallet extension and try again."
  );
}

/**
 * 2. METEOR WALLET (NEP-413)
 * Direct Web3 connection using the Meteor Wallet browser extension.
 *
 * The account is NOT trusted on its word: the server issues a challenge, the
 * wallet signs it with the Ed25519 key that owns the account, and the server
 * verifies that signature against the on-chain access keys. A session is only
 * created if the server answers `verified: true`.
 *
 * The challenge and the verification both run in the desk web app itself, not
 * in the board API: logging in must not depend on the relay to the edge node
 * being alive.
 */
export async function authenticateWithMeteor(
  network: "testnet" | "mainnet" = DEFAULT_NETWORK
): Promise<WalletSession> {
  if (typeof window === "undefined") {
    throw new Error("Window environment not available");
  }

  const win = window as any;
  const injected = win.meteorWallet || win.near || win.meteor || null;
  let sdkWallet: any | null = null;

  // The official SDK talks to the extension bridge (window.meteorCom) or
  // falls back to web connect.
  try {
    const { MeteorWallet } = await import("@meteorwallet/sdk");
    const { BrowserLocalStorageKeyStore } = await import("@near-js/keystores-browser");
    const keyStore = new BrowserLocalStorageKeyStore(window.localStorage, "_meteor_wallet");
    sdkWallet = new MeteorWallet({ networkId: network, keyStore: keyStore as any });
  } catch (err: unknown) {
    console.warn("MeteorWallet SDK not available, using the injected extension:", err);
  }

  if (!sdkWallet && !injected) {
    throw new Error(
      "Meteor Wallet was not detected in this browser. Install the Meteor Wallet extension and reload NearDesk."
    );
  }

  // ---------------------------------------------------------------------
  // 1. Challenge: a fresh nonce-bound message to sign
  // ---------------------------------------------------------------------
  let chalRes: Response;
  try {
    chalRes = await postJsonWithRetry("/v1/auth/wallet/challenge", {});
  } catch {
    throw new Error(
      "Cannot reach the NearDesk authentication service. Check your internet connection and retry."
    );
  }

  if (!chalRes.ok) {
    throw new Error(await gatewayErrorMessage(chalRes));
  }

  const chal: WalletChallenge = await chalRes.json();
  if (!chal?.challenge || !chal?.nonce || !chal?.sign_nonce) {
    throw new Error("The authentication service returned a malformed challenge.");
  }

  // ---------------------------------------------------------------------
  // 2. Sign: the wallet proves it holds the private key of the account
  // ---------------------------------------------------------------------
  const { accountId, publicKey, signature, mode } = await signChallengeWithWallet(
    chal,
    sdkWallet,
    injected,
    network
  );

  if (!accountId || !publicKey || !signature) {
    throw new Error(
      "The wallet did not return a complete signature. Approve the request in the Meteor Wallet extension and try again."
    );
  }

  // ---------------------------------------------------------------------
  // 3. Verify: the server checks the signature against the on-chain key
  // ---------------------------------------------------------------------
  let verifyRes: Response;
  try {
    verifyRes = await postJsonWithRetry("/v1/auth/wallet/verify", {
      account_id: accountId,
      public_key: publicKey,
      signature,
      nonce: chal.nonce,
      sign_nonce: chal.sign_nonce,
      timestamp: chal.timestamp,
      tag: chal.tag,
      network,
      // Which framing the browser verified locally. If the server disagrees
      // with the browser, the answer says so instead of blaming the wallet.
      client_mode: mode || undefined,
    });
  } catch {
    throw new Error(
      "Lost the connection to the NearDesk authentication service while verifying the wallet signature."
    );
  }

  if (!verifyRes.ok) {
    const err = await verifyRes.json().catch(() => ({}));
    if (!mode && err.code === "INVALID_SIGNATURE") {
      throw new Error(
        "The wallet signed something that does not match the NearDesk challenge. Approve the request that shows the 'NearDesk Sovereign Auth' text and retry."
      );
    }
    throw new Error(
      err.detail || err.error || `Cryptographic verification failed (HTTP ${verifyRes.status}).`
    );
  }

  const authData = await verifyRes.json();
  if (!authData?.verified) {
    throw new Error(authData?.error || "Cryptographic verification failed.");
  }

  // ---------------------------------------------------------------------
  // 4. Session: built from the server's verified result, nothing else
  // ---------------------------------------------------------------------
  const { balance_near } = await queryNearAccountBalance(accountId, network);
  const verifiedAt = authData.signature_verified_at
    ? Math.round(authData.signature_verified_at * 1000)
    : Date.now();

  const session: WalletSession = {
    connected: true,
    account_id: accountId,
    network,
    provider: "meteor",
    balance_near,
    public_key: authData.public_key || publicKey,
    signature,
    role: authData.role === "operator_owner" ? "operator_owner" : "guest_fenced",
    fencing_mode: authData.fencing_mode || "on_chain_ed25519",
    verified_at: verifiedAt,
    connected_at: Date.now(),
  };

  // Cookie is already set by verify. Memory Bearer only via setup-bearer when needed.
  saveWalletSession(session);
  return session;
}

