export interface TelemetryData {
  timestamp: number;
  board_type: string;
  is_jetson: boolean;
  cpu_percent: number;
  memory: {
    total_mb: number;
    used_mb: number;
    percent: number;
  };
  disk: {
    total_gb: number;
    used_gb: number;
    percent: number;
  };
  gpu: {
    device: string | null;
    load_percent: number | null;
    temperature_c: number | null;
    power_watts: number | null;
    source?: string;
  };
  status: string;
}

export interface BudgetStatus {
  max_budget_usd: number;
  warning_budget_usd: number;
  total_spent_usd: number;
  remaining_budget_usd: number;
  percent_used: number;
  total_calls: number;
  total_prompt_tokens: number;
  total_completion_tokens: number;
  hard_limit_reached: boolean;
  warning_reached: boolean;
}

export interface AccountBudget {
  account_id: string;
  allocated_usd: number;
  spent_usd: number;
  remaining_usd: number;
  percent_used: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  calls: number;
  updated_at: number;
  history?: Array<{ ts: number; by: string; action: string; from: number; to: number }>;
}

export interface AccountBudgetSummary {
  ceiling_usd: number;
  allocated_usd: number;
  unallocated_usd: number;
  spent_usd: number;
  accounts: AccountBudget[];
}

export interface NearAccountStatus {
  exists: boolean;
  account_id: string;
  balance_near: number;
  balance_yocto?: string;
  network: string;
  funding_help?: string;
}

export interface BoardPairingStatus {
  paired: boolean;
  board_id: string;
  hardware_type: string;
  ip_address: string;
  connection_type: string;
  near_owner: string;
  paired_at: number;
  status: string;
}

export interface DiscoveredNode {
  label: string;
  url: string;
  type: string;
  reachable: boolean;
  detected_hardware?: string;
  /** The serial the board reports for itself, when it answered. */
  board_id?: string;
  status: string;
}

/**
 * A board assigned to the operator in the hardware registry.
 * `on_chain_registration` tells whether its on-chain identity is anchored yet.
 */
export interface FleetBoard {
  board_id: string;
  hardware_type: string;
  endpoint: string;
  connection_type: string;
  paired_at: number;
  owner: string;
  on_chain_registration?: string;
  connected?: boolean;
  declaration_verified?: boolean;
  declaration_pubkey?: string;
}

export interface FleetRegistry {
  operator: string;
  role?: string;
  boards: FleetBoard[];
  count: number;
  connected_boards?: Array<{ board_id: string; connected?: boolean; hardware?: string }>;
  /**
   * The chain could not be read, so the list is unknown (not empty).
   * The UI has to say "the registry is unreachable", never "you have no boards".
   */
  chain_error?: boolean;
  detail?: string;
  source?: string;
}

export interface DerivedAddress {
  chain: string;
  chain_family: string;
  near_account: string;
  derivation_path: string;
  derived_address: string;
  mpc_contract: string;
  supported_assets: string[];
}

export interface IntentQuote {
  ok: boolean;
  source?: string;
  asset_in: string;
  asset_out: string;
  asset_in_id?: string;
  asset_out_id?: string;
  chain_in?: string;
  chain_out?: string;
  amount_in: string;
  amount_out: string;
  amount_out_usd?: string;
  min_amount_out: string;
  expiration: number;
  deadline?: string;
  time_estimate?: number;
  quote_id?: string;
  recipient?: string;
  refund_to?: string;
}

export interface IntentPreparation {
  requires_approval: boolean;
  approval_id: string;
  status: string;
  intent: {
    asset_in: string;
    asset_out: string;
    amount_in: string;
    expected_out: string;
    min_amount_out: string;
    recipient: string;
    quote_id?: string;
    execution?: string;
    description: string;
  };
}

export interface ApprovalRequest {
  id: string;
  action_type: string;
  title: string;
  description: string;
  payload: Record<string, any>;
  risk_level: string;
  created_at: number;
  status: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  tier?: string;
  tools?: Array<{
    tool: string;
    arguments?: Record<string, any>;
    output: any;
  }>;
  timestamp: number;
}

export interface AccessKeyInfo {
  public_key: string;
  kind: "full_access" | "function_call";
  receiver_id?: string;
  method_names?: string[];
  allowance_near?: number | null;
}

export interface KeyFencingAccount {
  account_id: string;
  role: string;
  reachable: boolean;
  exists: boolean | null;
  keys: AccessKeyInfo[];
  full_access_keys: number;
}

export interface KeyFencingStatus {
  network: string;
  accounts: KeyFencingAccount[];
  checked_at: number;
}

export interface AuditEntry {
  id: string;
  action_type: string;
  title: string;
  operator: string;
  payload_hash: string;
  status: "pending" | "anchored" | "not_anchored";
  tx_hash: string | null;
  explorer_url: string | null;
  block_hash: string | null;
  reason: string | null;
  timestamp: number;
  verified_on_chain: boolean;
}

export interface AgentProfile {
  did: string;
  name: string;
  version: string;
  owner: string;
  hardware_node: string;
  registry_status: string;
  near_ai_hub_url: string;
  capabilities: Array<{
    name: string;
    chains?: string[];
    contract?: string;
    description: string;
  }>;
  security_specs: {
    fencing: string;
    approval_gates: string;
    max_cloud_budget_usd: number;
  };
  last_active: number;
}

export interface AgentEconomyMetrics {
  receiving_account: string;
  network: string;
  total_earned_near: number;
  total_tasks_fulfilled: number;
  active_services: Array<{
    name: string;
    key: string;
    fee_near: number;
    params: string;
  }>;
  recent_tasks: Array<{
    task_id: string;
    client_agent: string;
    service_type: string;
    payment_near: number;
    payment_tx_hash: string;
    timestamp: number;
    status: string;
  }>;
}

/** Result of re-checking, from the chain alone, that a board belongs to its owner's wallet. */
export interface DIDAnchorCheck {
  anchored: boolean;
  did?: string;
  owner?: string;
  board_id?: string;
  contract?: string;
  reason?: string;
  detail?: string;
  registered_at_block?: number;
  checks: Array<{ name: string; ok: boolean; detail?: string }>;
}

export interface W3CDIDDocument {
  "@context": string[];
  id: string;
  alsoKnownAs?: string[];
  controller: string | string[];
  verificationMethod: Array<{
    id: string;
    type: string;
    controller: string;
    publicKeyMultibase?: string;
    publicKeyNear?: string;
    blockchainAccountId?: string;
  }>;
  authentication: string[];
  assertionMethod: string[];
  capabilityInvocation: string[];
  service: Array<{
    id: string;
    type: string;
    serviceEndpoint: string;
  }>;
}

export interface VerifiableCredential {
  "@context": string[];
  id: string;
  type: string[];
  issuer: string;
  issuanceDate: string;
  credentialSubject: Record<string, any>;
  proof: {
    type: string;
    created: string;
    verificationMethod: string;
    proofPurpose: string;
    jws: string;
  };
}

export interface FileEntry {
  name: string;
  type: "dir" | "file";
  size: number;
  extension?: string | null;
}

export interface FileListing {
  ok: boolean;
  path: string;
  relative_path: string;
  entries: FileEntry[];
  error?: string;
}

export interface FileContent {
  ok: boolean;
  path: string;
  name: string;
  size: number;
  content: string;
  truncated: boolean;
  error?: string;
}

export interface BoardInfoDetail {
  ok: boolean;
  hostname: string;
  platform: string;
  architecture: string;
  python: string;
  is_jetson: boolean;
  hardware_model: string;
  jetpack_version: string;
  power_mode: string;
  uptime_seconds: number;
}

export interface BoardHealthDetail {
  ok: boolean;
  cpu: {
    percent: number;
    cores: number;
    per_core: number[];
  };
  ram: {
    total_mb: number;
    used_mb: number;
    percent: number;
    swap_used_mb: number;
    swap_total_mb: number;
  };
  disk: {
    total_gb: number;
    used_gb: number;
    percent: number;
  };
  thermals: {
    cpu_temp_c: number | null;
    gpu_temp_c: number | null;
    thermal_status: string | null;
  };
  power: {
    watts: number | null;
    mode: string;
  };
  gpu: {
    device: string | null;
    load_percent: number | null;
    temperature_c: number | null;
    power_watts: number | null;
    source?: string;
  };
}

export interface ProcessItem {
  pid: number;
  name: string;
  cpu_percent: number;
  memory_mb: number;
  status: string;
}

export interface BrowserStatus {
  ok: boolean;
  status: string;
  url: string;
  title: string;
  has_screenshot: boolean;
  engine: string;
  interactive?: boolean;
  sandboxed: boolean;
}

export interface JobItem {
  id: string;
  name: string;
  kind: string;
  status: string;
  cpu_usage: number;
  created_at: number;
  started_at: number;
  details: string;
  command?: string;
  pid?: number | null;
  port?: number | null;
  exit_code?: number | null;
  ended_at?: number | null;
  note?: string;
}

export interface MemoryDoc {
  ok: boolean;
  content: string;
  path?: string;
  error?: string;
}


export interface VaultSecret {
  name: string;
  masked_preview: string;
  created_at: string;
  updated_at: string;
}

export interface BrainItem {
  name: string;
  angle: string;
  method: string;
  created_at: string;
  updated_at: string;
}
