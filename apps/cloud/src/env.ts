export interface Env {
  DB: D1Database;
  /** One Durable Object per board: holds its outbound socket and bridges HTTP onto it. */
  RELAY: DurableObjectNamespace;

  /** NEAR AI Cloud (OpenAI compatible). The key never leaves this Worker. */
  NEARAI_BASE_URL: string;
  NEARAI_API_KEY?: string;

  /** Operator sessions are HMAC-signed with this secret (shared with the desk web app). */
  DESK_AUTH_SECRET?: string;

  /** Signs the /judges sandbox sessions. A different secret from the one above, and the only one the sandbox board holds. */
  SANDBOX_AUTH_SECRET?: string;

  /**
   * NEAR accounts that administer the desk (comma separated): they allocate AI credit, are not bound
   * by an allocation and may open boards to evaluators. Empty means nobody. Owning a board is NOT
   * enough: anyone can pair one, so it can never grant anything desk-wide.
   */
  DESK_ADMINS?: string;

  /** The hard ceiling for the whole desk, in USD. Credits can never promise more than this. */
  DESK_CEILING_USD: string;

  /** The model behind each tier. The board picks a tier, never a model. */
  TIER_LIGHT: string;
  TIER_SMART: string;
  TIER_HEAVY: string;
}

export const nowSec = () => Math.floor(Date.now() / 1000);
