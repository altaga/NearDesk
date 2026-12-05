import { Env } from "../env";
import { HttpError, json } from "../http";
import { Router } from "../router";
import { rateLimit } from "../ratelimit";
import { isDeskAdmin, requireSession } from "../session";
import { release, reserve, settle, getAccount } from "../budget/service";
import { costUsd, knownPrice, worstCaseUsd } from "../pricing";

type Tier = "light" | "smart" | "heavy";
const TIERS: Tier[] = ["light", "smart", "heavy"];
const ALLOWED_ROLES = new Set(["system", "user", "assistant", "tool"]);
const DEFAULT_MAX_TOKENS = 2048;
const MAX_TOKENS_CAP = 4096;
const MAX_BODY_BYTES = 1_000_000;
const MAX_MESSAGES = 64;
const MAX_TEMPERATURE = 1.5;

function modelFor(env: Env, tier: Tier): string {
  const model = { light: env.TIER_LIGHT, smart: env.TIER_SMART, heavy: env.TIER_HEAVY }[tier];
  if (typeof model !== "string" || !model.trim()) {
    throw new HttpError(503, "gateway_unconfigured", `Tier ${tier} has no model configured.`);
  }
  return model.trim();
}

function sanitizeMessages(raw: unknown): Record<string, unknown>[] {
  if (!Array.isArray(raw) || raw.length === 0) {
    throw new HttpError(422, "missing_field", "messages is required.");
  }
  if (raw.length > MAX_MESSAGES) {
    throw new HttpError(413, "messages_too_many", `At most ${MAX_MESSAGES} messages per call.`);
  }
  return raw.map((item, i) => {
    if (!item || typeof item !== "object") {
      throw new HttpError(422, "invalid_field", `messages[${i}] must be an object.`);
    }
    const msg = item as Record<string, unknown>;
    const role = String(msg.role || "");
    if (!ALLOWED_ROLES.has(role)) {
      throw new HttpError(422, "invalid_field", `messages[${i}].role must be system, user, assistant or tool.`);
    }
    return msg;
  });
}

/**
 * The only door to NEAR AI Cloud. The board sends a tier, never a model and
 * never a key: this Worker picks the model, holds the key, charges the account
 * and the desk ceiling, and only then returns the completion.
 */
export function gatewayRoutes(router: Router<Env>): void {
  router.post("/v1/gateway/chat", async (req, env) => {
    const session = await requireSession(req, env);
    // Judge sessions may reach this route only after the board relay + tool
    // allowlist already gated them; do not forbidJudge here or demo chat breaks.
    if (!env.NEARAI_API_KEY) throw new HttpError(503, "gateway_unconfigured", "The AI gateway has no NEAR AI key configured.");

    const raw = await req.arrayBuffer();
    if (raw.byteLength > MAX_BODY_BYTES) throw new HttpError(413, "body_too_large", "Request too large.");
    let body: Record<string, unknown>;
    try {
      body = JSON.parse(new TextDecoder().decode(raw));
    } catch {
      throw new HttpError(400, "invalid_json", "Invalid JSON body.");
    }
    const messages = sanitizeMessages(body.messages);
    const tier = (body.tier ?? "light") as Tier;
    if (!TIERS.includes(tier)) throw new HttpError(422, "invalid_field", "tier must be light, smart or heavy.");

    await rateLimit(env, `chat:${session.sub}`, 60, 60);

    const model = modelFor(env, tier);
    // Refuse unpriced models: FALLBACK would over-reserve and over-bill by 10–50×.
    if (!knownPrice(model)) {
      throw new HttpError(
        503,
        "model_unpriced",
        `Tier ${tier} maps to ${model}, which has no desk price entry. Update pricing.ts or the TIER_* vars.`
      );
    }
    const maxTokens = Math.min(Math.max(1, Number(body.max_tokens) || DEFAULT_MAX_TOKENS), MAX_TOKENS_CAP);
    const temperatureRaw = typeof body.temperature === "number" ? body.temperature : 0.2;
    if (!Number.isFinite(temperatureRaw) || temperatureRaw < 0 || temperatureRaw > MAX_TEMPERATURE) {
      throw new HttpError(422, "invalid_field", `temperature must be between 0 and ${MAX_TEMPERATURE}.`);
    }
    const promptChars = JSON.stringify(messages).length + (body.tools ? JSON.stringify(body.tools).length : 0);
    const need = Math.round(worstCaseUsd(model, promptChars, maxTokens) * 1_000_000);

    const admin = isDeskAdmin(env, session);
    // Hold the worst case first; throws 402 when the account or the desk cannot cover it.
    await reserve(env, session.sub, admin, need);

    const payload: Record<string, unknown> = {
      model,
      messages,
      temperature: temperatureRaw,
      max_tokens: maxTokens,
      stream: false,
    };
    if (Array.isArray(body.tools) && body.tools.length) payload.tools = body.tools;

    let upstream: Response;
    try {
      upstream = await fetch(`${env.NEARAI_BASE_URL.replace(/\/$/, "")}/chat/completions`, {
        method: "POST",
        headers: { authorization: `Bearer ${env.NEARAI_API_KEY}`, "content-type": "application/json" },
        body: JSON.stringify(payload),
        signal: AbortSignal.timeout(55_000),
      });
    } catch (err) {
      await release(env, session.sub, need);
      throw new HttpError(502, "near_ai_unreachable", `NEAR AI Cloud did not answer: ${(err as Error).message}`);
    }

    if (!upstream.ok) {
      await release(env, session.sub, need);
      const detail = (await upstream.text()).slice(0, 300);
      throw new HttpError(upstream.status >= 500 ? 502 : upstream.status, "near_ai_error", `NEAR AI Cloud returned ${upstream.status}: ${detail}`);
    }

    const result = (await upstream.json()) as { usage?: { prompt_tokens?: number; completion_tokens?: number }; model?: string };
    const usage = result.usage;
    // No usage block: charge the worst case rather than let a call through for free.
    const promptTokens = Number(usage?.prompt_tokens) || (usage ? 0 : Math.ceil(promptChars / 3));
    const completionTokens = Number(usage?.completion_tokens) || (usage ? 0 : maxTokens);
    const cost = costUsd(model, promptTokens, completionTokens);
    // Never settle more than was reserved (token estimate can undercount chars/3).
    const costU = Math.min(need, Math.round(cost * 1_000_000));

    await settle(env, session.sub, need, { tier, model, costU, promptTokens, completionTokens });

    const account = await getAccount(env, session.sub);
    const { history: _history, ...accountBudget } = account;
    return json({
      ok: true,
      tier,
      model,
      result,
      metering: { prompt_tokens: promptTokens, completion_tokens: completionTokens, cost_usd: costU / 1_000_000 },
      account_budget: { ...accountBudget, unmetered: admin },
    });
  });
}
