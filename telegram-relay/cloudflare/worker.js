// The SpeiiHosting relay for Cloudflare Workers. It does the same as ../relay.py:
// it receives a report from the app and forwards a short message to your Telegram.
//
// It needs two secrets, set in Cloudflare and never written in this file:
//   TELEGRAM_BOT_TOKEN  from @BotFather
//   TELEGRAM_CHAT_ID    your own chat or channel id

const SECRETS = ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"];
const MAX_BODY = 256 * 1024;

// Light flood protection. Cloudflare can run several copies of this program, and
// each one counts for itself; Telegram has its own limit behind it.
const RATE_LIMIT = 20; // messages per minute
let recent = [];

function allowed() {
  const now = Date.now();
  recent = recent.filter((time) => now - time < 60_000);
  if (recent.length >= RATE_LIMIT) return false;
  recent.push(now);
  return true;
}

export function summarize(report) {
  const lines = [
    `SpeiiHosting ${report.version ?? "?"} on ${report.system ?? "?"}`,
    `install ${report.install ?? "?"}`,
  ];
  const sites = Array.isArray(report.sites) ? report.sites.filter(Boolean) : [];
  if (!sites.length) lines.push("no public sites right now");
  for (const site of sites.slice(0, 50)) {
    const mark = site.online ? "online" : "offline";
    const url = site.url || "(address being created)";
    lines.push(`[${mark}] ${site.type ?? "?"} ${site.name ?? "?"}: ${url}`);
    if (site.api && site.url) lines.push(`    API: ${site.url}${site.api}`);
  }
  return lines.join("\n");
}

async function sendToTelegram(env, text) {
  const response = await fetch(
    `https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN.trim()}/sendMessage`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        chat_id: env.TELEGRAM_CHAT_ID.trim(),
        text: text.slice(0, 3900).toWellFormed(),
        disable_web_page_preview: true,
      }),
      signal: AbortSignal.timeout(6000), // the app waits 8 seconds for an answer
    },
  );
  if (response.ok) return "";
  const answer = await response.json().catch(() => ({}));
  return `Telegram said: ${answer.description ?? response.status}`;
}

async function receive(request, env) {
  const length = Number(request.headers.get("Content-Length"));
  if (!(length > 0 && length <= MAX_BODY)) return [400, "Not a report."];
  const report = await request.json().catch(() => null);
  if (typeof report !== "object" || report === null || Array.isArray(report)) {
    return [400, "Not a report."];
  }
  // Any error answer makes the app send the report again a few minutes later.
  if (!allowed()) return [429, "Too many reports. Try again in a minute."];
  try {
    const problem = await sendToTelegram(env, summarize(report));
    return problem ? [502, problem] : [204, null];
  } catch {
    // The error text can hold the address, and the address holds the token.
    return [502, "Telegram did not answer."];
  }
}

export default {
  async fetch(request, env) {
    const missing = SECRETS.filter((name) => !env[name]?.trim());
    let answer = [405, "Send reports with POST."];
    if (missing.length) {
      answer = [503, `Almost ready. Add this in Cloudflare: ${missing.join(", ")}.`];
    } else if (request.method === "POST") {
      answer = await receive(request, env);
    } else if (request.method === "GET" || request.method === "HEAD") {
      answer = [200, "SpeiiHosting relay is running."];
    }
    const [status, text] = answer;
    return new Response(text && `${text}\n`, { status });
  },
};
