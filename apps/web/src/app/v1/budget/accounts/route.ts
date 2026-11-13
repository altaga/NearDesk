import { proxyToCloud } from "../../../../lib/server/cloud";

export const dynamic = "force-dynamic";

/** AI budget is served by the NearDesk cloud, never by a board. */
export async function GET(req: Request) {
  return proxyToCloud(req, "/v1/budget/accounts");
}
