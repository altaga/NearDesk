import { ApprovalRequest } from "./types";

/** Fired (on window) whenever the operator resolves an approval; detail is the resolved request. */
export const APPROVAL_RESULT_EVENT = "neardesk_approval_result";

export interface ApprovalOutcome {
  rejected: boolean;
  blocked: boolean;
  exitCode: number | null;
  output: string;
  command: string;
}

/** What actually happened to an approved (or rejected) request, read from what the board reported. */
export function approvalOutcome(req: ApprovalRequest): ApprovalOutcome {
  const result = (req.payload && req.payload.execution_result) || {};
  return {
    rejected: req.status === "rejected",
    blocked: !!result.blocked,
    exitCode: typeof result.exit_code === "number" ? result.exit_code : null,
    output: String(result.output ?? "").replace(/\s+$/, ""),
    command: String((req.payload && req.payload.command) || ""),
  };
}

/** One readable block for the chat. */
export function approvalOutcomeText(req: ApprovalRequest): string {
  const o = approvalOutcome(req);
  const what = o.command ? `\`${o.command}\`` : req.title;
  if (o.rejected) return `Rejected: ${what} was not run.`;
  if (o.blocked) return `${o.output || "Blocked by policy."}\n${what}`;
  if (req.action_type === "shell_execution") {
    const head = `Ran on the board: ${what} (exit ${o.exitCode ?? "?"})`;
    return o.output ? `${head}\n\n${o.output}` : head;
  }
  const link = String((req.payload?.execution_result as { explorer_url?: string } | undefined)?.explorer_url || "");
  const base = o.output ? `${req.title}: ${o.output}` : `${req.title}: approved.`;
  return link ? `${base}
${link}` : base;
}
