import { proxyToCloud } from "../../../../../lib/server/cloud";

export const dynamic = "force-dynamic";

/** Owner sets or tops up an account's AI credit. The cloud checks the owner claim. */
export async function PUT(req: Request, { params }: { params: Promise<{ id: string }> }) {
  return proxyToCloud(req, `/v1/budget/accounts/${encodeURIComponent((await params).id)}`);
}
