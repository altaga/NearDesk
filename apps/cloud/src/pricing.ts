/** NEAR AI Cloud list prices, USD per 1M tokens (from GET /v1/models). */

type Price = { input_per_m: number; output_per_m: number };

const PRICES: Record<string, Price> = {
  "qwen/qwen3.8-27b": { input_per_m: 0.04, output_per_m: 1.35 },
  "deepseek-ai/deepseek-v4.1-flash-1017": { input_per_m: 0.3, output_per_m: 1.2 },
  "z-ai/glm-5.3-flash": { input_per_m: 0.08, output_per_m: 0.5 },
};

/** Unknown models: high ceiling for reserve only — settle refuses unpriced models. */
const FALLBACK: Price = { input_per_m: 2.0, output_per_m: 10.0 };

function normalizeModel(model: string): string {
  return (model || "").trim().toLowerCase();
}

export function knownPrice(model: string): Price | null {
  return PRICES[normalizeModel(model)] ?? null;
}

export function priceOf(model: string): Price {
  return knownPrice(model) ?? FALLBACK;
}

export function costUsd(model: string, promptTokens: number, completionTokens: number): number {
  const p = priceOf(model);
  return Math.round(((promptTokens * p.input_per_m + completionTokens * p.output_per_m) / 1_000_000) * 1e6) / 1e6;
}

/** Worst case for one call: the prompt (~3 chars per token) plus a full-length completion. */
export function worstCaseUsd(model: string, promptChars: number, maxTokens: number): number {
  const p = priceOf(model);
  const prompt = promptChars / 3;
  return Math.ceil(((prompt * p.input_per_m + maxTokens * p.output_per_m) / 1_000_000) * 1e6) / 1e6;
}
