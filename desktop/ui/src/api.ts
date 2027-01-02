export type Kind = "frontend" | "dynamic" | "backend" | "bot";
export type Visibility = "quick" | "local" | "domain" | "private";

export interface Route {
  path: string;
  strip_prefix: boolean;
  backend?: string;
  frontend?: string;
}

/** What became of the question about a block: still waiting, or the answer was no. */
export type Review = "open" | "kept" | null;

/** The user's own database that a project uses. */
export interface Database {
  kind: string;
  name: string;
  local: boolean;
  port: number;
  state: "connected" | "running" | "off" | "online" | "unknown";
  /** False when only the packages in the code say so. */
  sure: boolean;
  help: string;
}

export interface Service {
  name: string;
  type: Kind;
  framework: string;
  source: string;
  source_exists: boolean;
  port: number | null;
  url: string | null;
  local_url: string | null;
  visibility: Visibility;
  desired_status: "running" | "stopped";
  blocked: boolean;
  review: Review;
  status: string;
  health: { status: string; http_status?: number; failures?: number };
  restarts: number;
  retry_in: number;
  cpu_percent: number;
  memory_bytes: number;
  routes: Route[];
  rollback_available: boolean;
  released_at: string | null;
  /** The version that going back leads to. After going back, that is the newer one. */
  previous: { released_at: string | null; newer: boolean } | null;
  /** Set on an API that is one project with this website. */
  part_of: string | null;
  env_file_present: boolean;
  data_directory: string;
  error: string | null;
  stages: { tunnel_connected: boolean | null; address_ready: boolean | null };
  /** Why there is no free address yet, and the seconds until it is asked for again. */
  address_problem: string | null;
  address_retry_in: number;
  databases: Database[];
  database_advice: string[];
}

export interface Job {
  id: string;
  action: string;
  name: string;
  status: "running" | "done" | "failed";
  step: string | null;
  steps: string[];
  api: string | null;
  started: number;
  finished: number | null;
  error: string | null;
  warnings: string[];
}

export interface State {
  version: string;
  welcome: boolean;
  /** Pressed Continue before, in a version that sent less. */
  returning: boolean;
  banned: { why: string; review: Review } | null;
  /** The newest version, when it is newer than this one. */
  update: string | null;
  hosting: boolean;
  problem: string | null;
  services: Service[];
  jobs: Job[];
  settings: {
    autostart: boolean;
    sleep_prevent: boolean;
    max_upload_mb: number;
    domain: string | null;
    // Host that public sites are reported to for abuse checks, or null when off.
    reporting: string | null;
  };
  tools: { nginx: boolean; cloudflared: boolean; node: boolean };
  data_folder: string;
  data_folder_open: boolean;
  data_folder_problem: string | null;
}

export type Part = Omit<Project, "pair"> & { folder: string };

export interface Pair {
  name: string;
  website: Part;
  api: Part;
  prefix: string;
  keep_prefix: boolean;
}

export interface Project {
  path: string;
  name: string;
  type: Kind | null;
  framework: string | null;
  runnable: boolean;
  message: string | null;
  needs: string[];
  build: boolean;
  port: number;
  env_example: boolean;
  has_env: boolean;
  databases: Database[];
  advice: string[];
  pair: Pair | null;
}

export type Level = "error" | "warning" | "info";

export interface LogEntry {
  id: string;
  time: number | null;
  level: Level;
  source: string;
  text: string;
  /** Without the steps inside libraries. */
  brief: string;
  title: string;
  where: string;
  page: string;
  hint: string;
  request: {
    method: string;
    path: string;
    status: number;
    ms?: number | null;
    visitor?: string;
    browser?: string;
  } | null;
}

/** The same error, however often it happened. */
export interface Problem {
  title: string;
  where: string;
  page: string;
  source: string;
  last: number | null;
  text: string;
  brief: string;
  hint: string;
  count: number;
  /** What visitors asked for when it happened. */
  requests: string[];
}

export interface LogResult {
  entries: LogEntry[];
  matching: number;
  counts: Record<Level, number>;
  /** Errors, warnings and the rest in each step of time. */
  bars: [number, number, number][];
  from: number;
  step: number;
  oldest: number | null;
  problems: Problem[];
  sources: string[];
  browser_errors: boolean | null;
}

declare global {
  interface Window {
    __TAURI__?: { core: { invoke<T>(command: string): Promise<T> } };
    speiiDropped?: (path: string) => void;
  }
}

// The token arrives after '#', which is never sent anywhere. Keep it for reloads
// and take it out of the visible address.
const fragment = location.hash.slice(1);
if (fragment) {
  sessionStorage.setItem("token", fragment);
  history.replaceState(null, "", location.pathname);
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/${path}`, {
      method,
      headers: { Authorization: `Bearer ${sessionStorage.getItem("token") ?? ""}` },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Error("The hosting core is not answering. Close this window and open it again.");
  }
  const value = await response.json();
  if (!response.ok) throw new Error(value.error ?? "Something went wrong.");
  return value as T;
}

const site = (name: string) => `services/${encodeURIComponent(name)}`;

export const api = {
  state: () => request<State>("GET", "state"),
  inspect: (path: string) => request<Project>("POST", "inspect", { path }),
  host: (values: object) => request<Job>("POST", "services", values),
  act: (name: string, action: string, values: object = {}) =>
    request<Job>("POST", `${site(name)}/${action}`, values),
  logs: (name: string, kind: string) =>
    request<{ text: string }>("GET", `${site(name)}/logs?kind=${kind}`),
  searchLogs: (name: string, ask: Record<string, string>) =>
    request<LogResult>("GET", `${site(name)}/logs/search?${new URLSearchParams(ask)}`),
  browserErrors: (name: string, on: boolean) => request<object>("POST", `${site(name)}/browser-errors`, { on }),
  env: (name: string) => request<{ content: string }>("GET", `${site(name)}/env`),
  saveEnv: (name: string, content: string, restart: boolean) =>
    request<Partial<Job>>("POST", `${site(name)}/env`, { content, restart }),
  settings: (values: object) => request<object>("POST", "settings", values),
  hosting: (running: boolean) => request<object>("POST", "hosting", { running }),
  zones: (token: string) => request<{ domains: string[] }>("POST", "domain/zones", { token }),
  connect: (token: string, domain: string) =>
    request<{ domain: string }>("POST", "domain/connect", { token, domain }),
  dataFolder: (path: string, confirm = false) =>
    request<{ folder: string }>("POST", "data-folder", { path, confirm }),
  welcome: () => request<object>("POST", "welcome"),
  review: (text: string, name?: string) => request<object>("POST", "review", { text, name }),
  open: (target: string, name?: string) => request<object>("POST", "open", { target, name }),
};

export const pickFolder = window.__TAURI__
  ? () => window.__TAURI__!.core.invoke<string | null>("pick_folder")
  : null;
