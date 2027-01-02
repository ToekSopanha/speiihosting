import type { Job, Service, State } from "./api";

export type Tone = "good" | "busy" | "bad" | "off";

export interface Status {
  tone: Tone;
  short: string;
  long: string;
  /** People can open it, although something is wrong. */
  open?: boolean;
}

export const KINDS: Record<string, { name: string; hint: string }> = {
  frontend: { name: "Website", hint: "Pages and files, like React, Vue or plain HTML" },
  dynamic: { name: "Web app", hint: "Runs its own server, like Next.js, Express, Django or FastAPI" },
  backend: { name: "Private API", hint: "Only your own sites can reach it" },
  bot: { name: "Bot or worker", hint: "Runs all day without a web page, like a Telegram bot" },
};

const JOBS: Record<string, string> = {
  host: "Setting up",
  deploy: "Updating",
  rollback: "Restoring",
  start: "Starting",
  stop: "Stopping",
  restart: "Restarting",
  remove: "Removing",
  visibility: "Changing address",
  link: "Connecting",
  unlink: "Disconnecting",
};

/** The API that is shown, updated and removed together with this website. */
export function apiOf(service: Service, state: State): Service | undefined {
  const backend = service.routes.find((route) => route.backend)?.backend;
  return state.services.find((other) => other.name === backend && other.part_of === service.name);
}

/** Everything the list shows: an API that belongs to a website is not a project of its own. */
export function projectsOf(state: State): Service[] {
  const parts = new Set(state.services.map((service) => apiOf(service, state)?.name));
  return state.services.filter((service) => !parts.has(service.name));
}

export function activeJob(state: State, name: string): Job | undefined {
  return state.jobs.find((job) => (job.name === name || job.api === name) && job.status === "running");
}

export function statusOf(service: Service, state: State): Status {
  const own = statusAlone(service, state);
  const api = apiOf(service, state);
  if (!api || own.tone !== "good") return own;
  const other = statusAlone(api, state);
  if (other.tone === "bad") {
    const long = `The website is online, but its API is not working. ${other.long}`;
    return { tone: "bad", short: "API problem", long, open: true };
  }
  return other.tone === "good" ? own : { ...other, long: `The website is ready. Its API: ${other.long}` };
}

function statusAlone(service: Service, state: State): Status {
  const job = activeJob(state, service.name);
  if (job) {
    return { tone: "busy", short: JOBS[job.action] ?? "Working", long: `${job.step ?? "Working"}…` };
  }
  if (service.desired_status === "stopped") {
    return { tone: "off", short: "Stopped", long: "Nobody can open it until you start it." };
  }
  if (!state.hosting) {
    return { tone: "off", short: "Paused", long: "Hosting is paused for all your projects." };
  }
  if (service.blocked) {
    return {
      tone: "bad",
      short: "Turned off",
      long:
        service.type === "bot"
          ? "SpeiiHosting's developer turned this bot off for breaking the rules. Your files are safe."
          : "SpeiiHosting's developer turned this public site off for breaking the rules. Your files are safe, and you can still choose \"Only this computer\".",
    };
  }
  if (service.status === "crashed" && service.type === "frontend" && service.error) {
    return { tone: "bad", short: "Not working", long: service.error };
  }
  const crashed = service.status === "crashed";
  const off = service.databases.find((database) => database.state === "off" && (database.sure || crashed));
  if (off && (crashed || service.status === "running")) {
    const again = crashed ? " Your project then starts again by itself." : "";
    return {
      tone: "bad",
      short: "Database is off",
      long: `${off.kind} is not running on this computer. ${off.help}${again}`,
      open: !crashed,
    };
  }
  if (crashed || service.status === "recovery_required") {
    const retry = service.retry_in ? ` Next try in ${service.retry_in} seconds.` : "";
    return { tone: "bad", short: "Not working", long: `It keeps stopping by itself.${retry} The logs show why.` };
  }
  if (service.status !== "running") {
    return { tone: "busy", short: "Starting", long: "It will be ready in a moment." };
  }
  // It answered, so it is not still starting.
  if (service.health.status === "unhealthy" && (service.health.http_status ?? 0) >= 500) {
    return {
      tone: "bad",
      short: "Error in the app",
      long: `Your app runs, but answers with error ${service.health.http_status}. The mistake is in the app's own code or settings. The logs show where.`,
    };
  }
  if (service.health.status === "unhealthy" && (service.health.failures ?? 3) < 3) {
    return { tone: "busy", short: "Starting", long: "Waiting for it to answer…" };
  }
  if (service.health.status === "unhealthy") {
    return { tone: "bad", short: "Not answering", long: "It is running but does not answer requests. The logs may show why." };
  }
  if (service.visibility !== "private" && state.problem) {
    return { tone: "bad", short: "Address problem", long: state.problem };
  }
  switch (service.visibility) {
    case "quick":
      if (!service.url && service.address_problem) {
        const wait = service.address_retry_in;
        const again = wait > 5 ? `The app asks again in ${wait} seconds.` : "The app asks again in a moment.";
        return { tone: "bad", short: "No address yet", long: `${service.address_problem} ${again}` };
      }
      if (!service.url) return { tone: "busy", short: "Getting address", long: "Asking Cloudflare for a free web address…" };
      if (!service.stages.address_ready) {
        return {
          tone: "busy",
          short: "Almost online",
          long: "Cloudflare is publishing your address. This can take 10 minutes or more. The link works as soon as this turns green.",
        };
      }
      return { tone: "good", short: "Online", long: "Anyone with this link can open it." };
    case "domain":
      return service.stages.tunnel_connected
        ? { tone: "good", short: "Online", long: "Anyone can open it on your domain." }
        : { tone: "busy", short: "Connecting", long: "Connecting your domain through Cloudflare…" };
    case "local":
      return { tone: "good", short: "On this computer", long: "Only this computer can open it." };
    default:
      return service.type === "backend"
        ? { tone: "good", short: "Running", long: "Private. Connect it to a website so visitors can use it." }
        : { tone: "good", short: "Running", long: "Running in the background and restarted if it stops." };
  }
}
