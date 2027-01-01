import type { Job, Service, State } from "./api";

export type Tone = "good" | "busy" | "bad" | "off";

export interface Status {
  tone: Tone;
  short: string;
  long: string;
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

export function activeJob(state: State, name: string): Job | undefined {
  return state.jobs.find((job) => job.name === name && job.status === "running");
}

export function statusOf(service: Service, state: State): Status {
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
          ? "SpeiiHosting's developer turned this bot off for breaking the rules. Your files are safe. If this is a mistake, write to github.com/ToekSopanha/speiihosting/issues."
          : "SpeiiHosting's developer turned this public site off for breaking the rules. Your files are safe, and you can still choose \"Only this computer\". If this is a mistake, write to github.com/ToekSopanha/speiihosting/issues.",
    };
  }
  if (service.status === "crashed" || service.status === "recovery_required") {
    const retry = service.retry_in ? ` Next try in ${service.retry_in} seconds.` : "";
    return { tone: "bad", short: "Not working", long: `It keeps stopping by itself.${retry} The logs show why.` };
  }
  if (service.status !== "running") {
    return { tone: "busy", short: "Starting", long: "It will be ready in a moment." };
  }
  if (service.health.status === "unhealthy") {
    return { tone: "bad", short: "Not answering", long: "It is running but does not answer requests. The logs may show why." };
  }
  if (service.visibility !== "private" && state.problem) {
    return { tone: "bad", short: "Address problem", long: state.problem };
  }
  switch (service.visibility) {
    case "quick":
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
