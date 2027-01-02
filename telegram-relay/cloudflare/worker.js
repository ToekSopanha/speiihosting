// The SpeiiHosting relay for Cloudflare Workers. It does the same as ../relay.py:
// it receives a report from the app and forwards a short message to your Telegram.
//
// It needs two secrets, set in Cloudflare and never written in this file:
//   TELEGRAM_BOT_TOKEN  from @BotFather
//   TELEGRAM_CHAT_ID    your own chat or channel id
// and can use a third one, to ask Google if an address is on its list of bad sites:
//   SAFE_BROWSING_KEY   from the Google Cloud console
//
// In a group with topics, it sends users, projects and security alerts to their own topic.
// It looks at every new public site (see checks.js) and tells you what it found.
// The Block and Ban buttons need the KV storage named BLOCKS, which Cloudflare makes by
// itself (see wrangler.toml). Without it, everything else still works.

import { digest, examine, examineBot, RESULTS } from "./checks.js";

const SECRETS = ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"];
const MAX_BODY = 256 * 1024;

// Light flood protection. Cloudflare can run several copies of this program, and
// each one counts for itself; Telegram has its own limit behind it.
const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const MESSAGES_PER_MINUTE = 20;
const MESSAGES_PER_SENDER = 8; // so one sender cannot use up everybody's share
const QUESTIONS_PER_SENDER = 120; // many people can share one address
const NEW_USERS_PER_HOUR = 100; // made-up reports must not fill the free storage
const HELLOS_PER_SENDER = 15; // a whole class can share one address
const REVIEWS_PER_SENDER = 5; // in an hour
const CHECKS_PER_REPORT = 3; // Cloudflare gives each report little time on the free plan
const visits = new Map();

// The sender's address is only a key in this memory.
function allowed(who, limit, window = MINUTE) {
  const now = Date.now();
  if (visits.size > 5000 && !visits.has(who)) {
    for (const [name, { times, window: kept }] of visits) {
      if (!(now - times.at(-1) < kept)) visits.delete(name);
    }
    if (visits.size > 5000) return false;
  }
  const times = (visits.get(who)?.times ?? []).filter((time) => now - time < window);
  const free = times.length < limit;
  if (free) times.push(now);
  visits.set(who, { times, window });
  return free;
}

const TYPES = { frontend: "Website", dynamic: "Web app", backend: "API", bot: "Bot" };
const EVENTS = {
  new: "🟢 New site online",
  online: "🟢 Site online",
  address: "🔄 New address",
  changed: "✏️ Site changed",
  same: "🕒 Still online",
  offline: "🔴 Site offline",
  removed: "⚪ No longer public",
  blocked: "🚫 Blocked and offline",
};
const BOT_EVENTS = {
  new: "🤖 New bot running",
  online: "🤖 Bot running",
  address: "🔄 Bot changed",
  changed: "✏️ Bot changed",
  same: "🕒 Still running",
  offline: "🔴 Bot stopped",
  removed: "⚪ Bot removed",
  blocked: "🚫 Blocked and stopped",
};
const MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" ");
// Telegram refuses a whole message when one button has an address it does not like.
const LINK = /^https:\/\/[a-z0-9-]+(\.[a-z0-9-]+)+(\/[\w.~%/-]*)?$/i;
const MAX_TEXT = 3500; // Telegram allows 4096

// Names and titles are written by strangers: keep them short, on one line, and plain text.
function plain(value, limit) {
  const text = String(value ?? "").replace(/[\u202a-\u202e\u2066-\u2069]/g, "");
  return [...text.replace(/\s+/g, " ").trim()].slice(0, limit).join("");
}

function safe(value, limit) {
  const codes = { "&": "&amp;", "<": "&lt;", ">": "&gt;" };
  return plain(value, limit).replace(/[&<>]/g, (character) => codes[character]);
}

function describe(site) {
  const event = Object.hasOwn(EVENTS, site.event) ? site.event : site.online ? "online" : "offline";
  const bot = site.type === "bot";
  const titles = bot ? BOT_EVENTS : EVENTS;
  const down = bot ? "🔴 Still stopped" : "🔴 Still offline";
  const telegramBot = bot && String(site.url).startsWith("https://t.me/");
  const kind = [telegramBot ? "Telegram bot" : Object.hasOwn(TYPES, site.type) ? TYPES[site.type] : "Site"];
  if (site.framework && site.framework !== "custom") kind.push(safe(site.framework, 30));
  const lines = [
    `<b>${event === "same" && !site.online ? down : titles[event]}</b>`,
    `<b>${safe(site.name, 60) || "?"}</b> · ${kind.join(" · ")}`,
  ];
  if (site.title) lines.push(`📄 ${safe(site.title, 120)}`);
  if (site.url) lines.push(`🔗 ${safe(site.url, 200)}`);
  if (site.url && site.api) lines.push(`🔌 API: ${safe(site.url, 200)}${safe(site.api, 60)}`);
  const added = new Date(site.since ?? NaN);
  if (!Number.isNaN(added.getTime())) {
    const month = MONTHS[added.getUTCMonth()];
    lines.push(`📅 Added ${added.getUTCDate()} ${month} ${added.getUTCFullYear()}`);
  }
  return lines.join("\n");
}

// "🇰🇭 Phnom Penh, Cambodia", guessed by Cloudflare. It says XX or T1 when it does not know.
export function place(code, city) {
  if (!/^[A-Z]{2}$/.test(code ?? "") || code === "XX") return "";
  const flag = String.fromCodePoint(...[...code].map((letter) => letter.charCodeAt(0) + 127397));
  const country = new Intl.DisplayNames(["en"], { type: "region" }).of(code);
  return `${flag} ${city && city !== country ? `${safe(city, 60)}, ` : ""}${country}`;
}

// The same message that ../relay.py writes.
export function summarize(report, where = "") {
  if (!Array.isArray(report.sites)) {
    return { text: "✅ <b>Your bot works</b>\nThis is a test message.", buttons: [], silent: false };
  }
  const sites = report.sites.filter((site) => site && typeof site === "object");
  const news = sites.filter((site) => site.event !== "same");
  const computer = [safe(report.computer, 80), safe(report.system, 60)].filter(Boolean);
  const footer = [`💻 ${computer.join(" · ") || "?"}`];
  if (where) footer.push(`📍 ${where} (approximate)`);
  footer.push(`SpeiiHosting ${safe(report.version, 20) || "?"}`);
  // Tap it in Telegram to see every message from the same computer.
  const install = String(report.install ?? "").replace(/[^a-z0-9]/gi, "").slice(0, 32);
  if (install) footer.push(`#pc_${install}`);

  const blocks = [];
  const shown = news.length ? news : sites;
  let room = MAX_TEXT - footer.join("\n").length;
  for (const site of shown) {
    const block = describe(site);
    room -= block.length + 2;
    if (room < 0) break;
    blocks.push(block);
  }
  if (!sites.length) blocks.push("⚪ <b>No public sites</b>");
  const hidden = shown.length - blocks.length;
  if (hidden > 0) blocks.push(`… and ${hidden} more`);
  const others = news.length ? sites.filter((site) => site.event === "same" && site.online) : [];
  if (others.length) {
    const names = others.slice(0, 5).map((site) => safe(site.name, 60)).join(", ");
    const more = others.length > 5 ? ` and ${others.length - 5} more` : "";
    blocks.push(`Also online here: ${names}${more}`);
  }
  const buttons = shown
    .filter((site) => site.online && String(site.url).length <= 200 && LINK.test(site.url))
    .slice(0, 5)
    .map((site) => [{ text: `Open ${plain(site.name, 30)}`, url: site.url }]);
  const text = [...blocks, footer.join("\n")].join("\n\n");
  return { text, buttons, silent: sites.length > 0 && !news.length };
}

// Ask Telegram to do something. The answer is its own problem text, or "" when it worked.
async function telegram(env, method, body) {
  const response = await fetch(
    `https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN.trim()}/${method}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(6000), // the app waits 8 seconds for an answer
    },
  );
  if (response.ok) return "";
  const answer = await response.json().catch(() => ({}));
  return `Telegram said: ${answer.description ?? response.status}`;
}

async function sendMessage(env, { text, buttons = [], silent = false }, place) {
  const body = {
    text: text.toWellFormed(),
    parse_mode: "HTML",
    link_preview_options: { is_disabled: true },
    disable_notification: silent, // "still online" makes no sound
    reply_markup: { inline_keyboard: buttons },
  };
  const own = { chat_id: env.TELEGRAM_CHAT_ID.trim() };
  const problem = await telegram(env, "sendMessage", { ...(place ?? own), ...body });
  // A topic can be deleted or closed. Then the message goes to your own chat instead.
  return problem && place ? telegram(env, "sendMessage", { ...own, ...body }) : problem;
}

// --- Topics -------------------------------------------------------------------------
// In a Telegram group with topics, each kind of message can have its own place. The bot
// learns them when you make a topic, or when you send /setup in it.

const TOPICS = [
  ["security", /secur|alert/i, "Security alerts"],
  ["projects", /project|service|site/i, "Projects and services"],
  ["users", /user|people/i, "Information about users"],
];

// Each topic is saved on its own, because Telegram can tell about all three at once.
async function readTopics(env) {
  if (!env.BLOCKS) return {};
  const places = TOPICS.map(async ([name]) => [name, await env.BLOCKS.get(`topic:${name}`, "json")]);
  return Object.fromEntries(await Promise.all(places));
}

async function learnTopic(env, message, asked) {
  const created = message.forum_topic_created ?? message.reply_to_message?.forum_topic_created;
  const found = TOPICS.find(([name, words]) => asked ? name === asked : words.test(created?.name ?? ""));
  const place = { chat_id: message.chat.id, message_thread_id: message.message_thread_id };
  if (!found || !message.is_topic_message) {
    const text = "Open a topic in your group and send one of these there:\n"
      + TOPICS.map(([name, , about]) => `/setup_${name} – ${about}`).join("\n");
    return sendMessage(env, { text, silent: true }, place);
  }
  await env.BLOCKS.put(`topic:${found[0]}`, JSON.stringify(place));
  return sendMessage(env, { text: `✅ ${found[2]} will come here.`, silent: true }, place);
}

// --- Blocking -----------------------------------------------------------------------
// A button saves what you blocked. The app asks every few minutes, and then takes the
// site offline or stops completely. The app knows its computer by a random ID, and by a
// code made from the ID number of its Windows or Ubuntu, which is the same after a new
// installation of the app.

const INSTALL = /^[0-9a-f]{16}$/;
const SITE = INSTALL;
const MACHINE = INSTALL;
const ABUSE = { text: "📨 Report to Cloudflare too", url: "https://abuse.cloudflare.com/" };
// Each action, its label, and the action that undoes it.
const ACTIONS = {
  "s+": ["🚫 Block", "s-"],
  "s-": ["↩️ Unblock", "s+"],
  // Only in older messages: it turns off everything public, and not the app.
  "c+": ["⛔ Block this computer", "c-"],
  "c-": ["↩️ Unblock this computer", "c+"],
  "b?": ["⛔ Ban this computer"], // asks again first
  "b+": ["⛔ Yes, ban it", "b-"],
  "bx": ["✖️ Cancel"],
  "b-": ["↩️ Unban this computer", "b?"],
  "k?": ["🔍 Check again"],
  "r-": ["👍 Keep it blocked"],
};

const action = (name, install, site = "", suffix = "") => ({
  text: `${ACTIONS[name][0]}${suffix}`,
  callback_data: `${name} ${install} ${site}`,
});

// Sites are saved by this key, because a button has room for only 64 characters.
const siteKey = async (name) => (await digest(name)).slice(0, 16);

const randomSecret = () =>
  [...crypto.getRandomValues(new Uint8Array(32))].map((byte) => byte.toString(16).padStart(2, "0")).join("");

const readBlock = async (env, install) =>
  ({ computer: false, sites: {}, ...(await env.BLOCKS.get(`pc:${install}`, "json")) });

async function saveBlock(env, install, block) {
  const { computer, sites, banned, review } = block;
  const empty = !computer && !banned && !Object.keys(sites).length && !Object.keys(review ?? {}).length;
  if (empty) await env.BLOCKS.delete(`pc:${install}`);
  else await env.BLOCKS.put(`pc:${install}`, JSON.stringify(block));
}

let connected = "";

const setWebhook = (env, { origin, secret }) => telegram(env, "setWebhook", {
  url: `${origin}/telegram`,
  secret_token: secret,
  allowed_updates: ["callback_query", "message"],
});

// Telegram must know where to send the presses, and repeats a random secret with each one.
// The secret is not made from the token: somebody who found the token still cannot press.
// This tells Telegram once, and again after a new token. A new address of this relay is
// told at most once a day: the relay can have two.
async function canBlock(env, origin) {
  if (!env.BLOCKS) return false;
  const token = (await digest(`token ${env.TELEGRAM_BOT_TOKEN.trim()}`)).slice(0, 16);
  if (connected === token) return true;
  const last = await env.BLOCKS.get("webhook", "json");
  const known = last?.token === token && last.secret;
  if (!known || (last.origin !== origin && Date.now() - last.time > 24 * HOUR)) {
    const next = { token, origin, time: Date.now(), secret: known ? last.secret : randomSecret() };
    if (await setWebhook(env, next)) return false;
    await env.BLOCKS.put("webhook", JSON.stringify(next));
  }
  connected = token;
  return true;
}

// Opens Google Maps on the area, on purpose without a pin: Cloudflare knows about the city,
// and a pin would point at the house of somebody who has nothing to do with it.
function mapButton(cf) {
  const [latitude, longitude] = [cf?.latitude, cf?.longitude].map((value) => parseFloat(value));
  if (!(Math.abs(latitude) <= 90 && Math.abs(longitude) <= 180)) return [];
  const center = `${latitude.toFixed(2)}%2C${longitude.toFixed(2)}`;
  const url = `https://www.google.com/maps/@?api=1&map_action=map&center=${center}&zoom=11`;
  return [[{ text: "🗺 Open the area in Google Maps", url }]];
}

// One message for each new computer, and one when its app or system was updated. The app
// shows its user on the first screen that this is sent, with the IP address.
async function aboutUser(env, report, where, ip, cf) {
  if (!INSTALL.test(report.install)) return null;
  const key = `user:${report.install}`;
  const now = [report.version, report.system, report.computer].map((text) => plain(text, 80));
  const before = env.BLOCKS && (await env.BLOCKS.get(key, "json"));
  const since = before?.since ?? new Date().toISOString().slice(0, 10);
  const machine = MACHINE.test(report.machine) ? report.machine : before?.machine;
  const save = async () => {
    await env.BLOCKS?.put(key, JSON.stringify({ now, since, machine }));
    if (env.BLOCKS && machine && machine !== before?.machine) await learnMachine(env, machine, report.install);
  };
  if (before && now.join() === before.now.join()) {
    if (machine !== before.machine) await save();
    return null;
  }
  const [version, system, computer] = now.map((text) => safe(text, 80));
  const online = report.sites?.filter((site) => site?.online && site.type !== "bot").length;
  const bots = report.sites?.filter((site) => site?.online && site.type === "bot").length;
  const lines = [
    before ? "🔄 <b>User updated</b>" : "👤 <b>New user</b>",
    report.hello && !before && "Installed SpeiiHosting and opened it",
    `💻 ${computer || "Unknown computer"}`,
    `🖥 ${system || "Unknown system"}`,
    where && `📍 ${safe(where)} (approximate)`,
    /^[0-9a-f.:]{3,45}$/i.test(ip ?? "") && `🌍 IP <code>${ip}</code>`,
    `📦 SpeiiHosting ${version}`,
    online > 0 && `🌐 ${online} public ${online === 1 ? "site" : "sites"} online`,
    bots > 0 && `🤖 ${bots} ${bots === 1 ? "bot" : "bots"} running`,
    `📅 First seen ${since}`,
    `#pc_${report.install}`,
  ];
  return {
    text: lines.filter(Boolean).join("\n"),
    buttons: mapButton(cf),
    silent: Boolean(before),
    // Saved after the message arrived, so a lost one is sent again. The IP is not saved.
    save,
  };
}

// Which installs share one computer. More than a few can be a classroom that was copied
// from one disk: then one ban stops all of them.
async function learnMachine(env, machine, install) {
  const installs = (await env.BLOCKS.get(`machine:${machine}`, "json")) ?? [];
  if (!installs.includes(install) && installs.length < 100) {
    await env.BLOCKS.put(`machine:${machine}`, JSON.stringify([...installs, install]));
  }
  // It was banned while its old version had no code yet.
  const { banned } = await readBlock(env, install);
  if (banned) await env.BLOCKS.put(`ban:${machine}`, JSON.stringify(banned));
}

const machineOf = async (env, install) => (await env.BLOCKS.get(`user:${install}`, "json"))?.machine ?? "";

async function tellUser(env, user, topics) {
  const problem = await sendMessage(env, user, topics.users);
  if (!problem) await user.save().catch(() => {});
  return problem;
}

// --- Checking sites --------------------------------------------------------------------
// Every new public site, API and bot gets one message in the security topic: what it is,
// and if it looks bad. Later the relay looks again every few hours, and tells you only
// when something changed. Nothing is ever blocked without you.

const NEWS = ["new", "address", "changed"];
const KEPT = 30 * 24 * 3600; // seconds that a result is kept

const readSeen = async (env, install) => (await env.BLOCKS?.get(`seen:${install}`, "json")) ?? { sites: {} };

const isTelegramBot = (site) => String(site.url).startsWith("https://t.me/");

function tellResult(site, found, install, note = "") {
  const bot = site.type === "bot";
  const own = bot ? (isTelegramBot(site) ? "Telegram bot" : "Bot") : found.kind || TYPES[site.type] || "Site";
  const kind = [own];
  if (site.framework && site.framework !== "custom") kind.push(safe(site.framework, 30));
  const lines = [
    `<b>${RESULTS[found.result]}</b>`,
    `<b>${safe(site.name, 60) || "?"}</b> · ${kind.join(" · ")}`,
    site.title && `📄 ${safe(site.title, 150)}`,
    found.about && `💬 ${safe(found.about, 150)}`,
    found.why.length > 0 && `Why:\n${found.why.map((reason) => `• ${safe(reason, 200)}`).join("\n")}`,
    found.api && `🔌 API: ${safe(found.api, 200)}`,
    site.url && `🔗 ${safe(site.url, 200)}${site.api ? ` (API: ${safe(site.api, 60)})` : ""}`,
    install && `#pc_${install}`,
    note,
  ];
  return lines.filter(Boolean).join("\n");
}

const FORBIDDEN = "has words about sexual abuse of children";

function resultMessage(site, found, install, key, note) {
  const forbidden = found.why.includes(FORBIDDEN);
  const help = forbidden
    ? "\n\n<b>Do not open it</b>, and do not save or send a picture of it. Ban the computer, then tell the police."
    : "";
  const first = [];
  const openable = !forbidden && String(site.url).length <= 200 && LINK.test(site.url);
  if (openable) first.push({ text: `Open ${plain(site.name, 30)}`, url: site.url });
  const buttons = [first];
  if (key) {
    if (site.type !== "bot") first.push(action("k?", install, key));
    buttons.push([action("s+", install, key, site.type === "bot" ? " bot" : " site"), action("b?", install, key)]);
  }
  return {
    text: tellResult(site, found, install, note) + help,
    buttons: buttons.filter((row) => row.length),
    silent: !["bad", "look"].includes(found.result),
  };
}

const short = ({ name, type, framework, url, api, title }) => ({
  name: plain(name, 100), type, framework: plain(framework, 30), url, api, title: plain(title, 150),
});

async function checkSites(env, install, sites, topics, mayPress) {
  const known = INSTALL.test(install);
  const seen = known ? await readSeen(env, install) : { sites: {} };
  const keyed = await Promise.all(sites
    .filter((site) => site.online && (site.type === "bot" || LINK.test(site.url)))
    .map(async (site) => ({ site, key: await siteKey(String(site.name)), event: site.event })));
  const first = keyed.filter(({ key, event }) => !seen.sites[key] && ((known && env.BLOCKS) || NEWS.includes(event)));
  const news = keyed.filter(({ key, event }) => seen.sites[key] && NEWS.includes(event));
  const rest = keyed.filter(({ key, event, site }) => seen.sites[key] && !NEWS.includes(event) && site.type !== "bot");
  // Later looks take turns, so each site has one sometimes.
  const turn = rest.length ? (Math.floor(Date.now() / (6 * HOUR)) * CHECKS_PER_REPORT) % rest.length : 0;
  const chosen = [...first, ...news, ...rest.slice(turn), ...rest.slice(0, turn)].slice(0, CHECKS_PER_REPORT);

  let changed = false;
  await Promise.all(chosen.map(async ({ site, key, event }) => {
    const before = seen.sites[key];
    const isNews = !before || NEWS.includes(event);
    const found = site.type === "bot" ? examineBot(site) : await examine(env, site, before, isNews ? undefined : [0]);
    // A computer that sleeps is no news.
    if (before && found.closed) return;
    const worse = found.why.some((reason) => !before?.why.includes(reason));
    const tell = !before || before.result !== found.result || (worse && found.result !== "good");
    if (tell) {
      const message = resultMessage(short(site), found, known ? install : "", known && mayPress ? key : "");
      if (await sendMessage(env, message, topics.security)) return; // not told, so try again later
    }
    const next = { ...short(site), result: found.result, kind: found.kind, about: found.about, why: found.why, print: found.print };
    changed ||= JSON.stringify(next) !== JSON.stringify(before);
    seen.sites[key] = next;
  }));
  const old = Date.now() - (seen.saved ?? 0) > (KEPT * 1000) / 2;
  if (known && env.BLOCKS && chosen.length && (changed || old)) await saveSeen(env, install, seen);
}

async function saveSeen(env, install, seen) {
  const entries = Object.entries(seen.sites).slice(-60);
  const value = JSON.stringify({ saved: Date.now(), sites: Object.fromEntries(entries) });
  await env.BLOCKS.put(`seen:${install}`, value, { expirationTtl: KEPT });
}

// The button: look once more, and write the new result into the same message.
async function checkAgain(env, install, key, message) {
  const seen = await readSeen(env, install);
  const rows = message.reply_markup?.inline_keyboard ?? [];
  const open = rows.flat().find((button) => button.url && button.url !== ABUSE.url);
  const site = seen.sites[key] ?? (open && { name: open.text.slice("Open ".length), type: "frontend", url: open.url });
  if (!site?.url) return;
  const found = await examine(env, site, null, [0]);
  const time = new Date().toISOString().slice(11, 16);
  const next = resultMessage(site, found, install, key, `🔍 Checked again at ${time} UTC`);
  // Keep the buttons that you already pressed.
  const buttons = [next.buttons[0], ...rows.filter((row) => !row.some((button) => button.callback_data?.startsWith("k?")))];
  await telegram(env, "editMessageText", {
    chat_id: message.chat.id,
    message_id: message.message_id,
    text: next.text.toWellFormed(),
    parse_mode: "HTML",
    link_preview_options: { is_disabled: true },
    reply_markup: { inline_keyboard: buttons },
  });
  if (!seen.sites[key]) return;
  seen.sites[key] = { ...site, result: found.result, kind: found.kind, about: found.about, why: found.why, print: found.print };
  await saveSeen(env, install, seen);
}

// A warning about an attack on the relay itself, at most once an hour for each kind.
async function warn(env, text) {
  if (!allowed(`warn ${text}`, 1, HOUR)) return;
  const { security } = await readTopics(env).catch(() => ({}));
  await sendMessage(env, { text: `⚠️ ${text}` }, security).catch(() => {});
}

async function addBlockButtons(env, message, install, sites) {
  if (!INSTALL.test(install)) return;
  let running = false;
  for (const site of sites.slice(0, 20)) {
    const row = message.buttons.find(([open]) => site.url && open.url === site.url);
    const key = await siteKey(String(site.name));
    const name = ` ${plain(site.name, 30)}`;
    if (site.event === "blocked") message.buttons.push([action("s-", install, key, name)]);
    else if (row) row.push(action("s+", install, key));
    // A bot without a public link has nothing to open, but it can be stopped.
    else if (site.type === "bot" && site.online) message.buttons.push([action("s+", install, key, name)]);
    running ||= Boolean(site.online);
  }
  if (sites.some((site) => site.event === "blocked")) {
    // After a ban, every site says that it is blocked. One button brings all of them back.
    const { banned, computer } = await readBlock(env, install);
    if (banned) message.buttons = [[action("b-", install)]];
    else if (computer) message.buttons = [[action("c-", install)]];
  } else if (running) message.buttons.push([action("b?", install)]);
}

// --- A new version -------------------------------------------------------------------------
// GitHub knows the newest release, so nobody has to write its number here.

const RELEASES = "https://github.com/ToekSopanha/speiihosting/releases/latest";
const newest = { version: "", next: 0 };

async function latestVersion() {
  if (Date.now() < newest.next) return newest.version;
  newest.next = Date.now() + HOUR / 2;
  try {
    const answer = await fetch(RELEASES, { redirect: "manual", signal: AbortSignal.timeout(2000) });
    newest.version = answer.headers.get("Location")?.match(/\/tag\/v(\d{1,4}\.\d{1,4}\.\d{1,4})$/)?.[1] ?? newest.version;
  } catch {
    // Then the app says nothing about a new version for now.
  }
  return newest.version;
}

// What the app needs to know: is this computer banned, or any of its sites blocked?
async function verdict(env, { install, machine }) {
  if (!env.BLOCKS || !INSTALL.test(install)) return [204, null];
  const [block, ban, latest] = await Promise.all([
    readBlock(env, install),
    MACHINE.test(machine) ? env.BLOCKS.get(`ban:${machine}`, "json") : null,
    latestVersion(),
  ]);
  const banned = block.banned ?? ban;
  const blocked = {
    computer: block.computer || Boolean(banned), // all that older versions understand
    sites: Object.keys(block.sites),
    ...(banned && { banned: true, why: banned.why ?? "" }),
    ...(block.review && { review: block.review }),
  };
  return [200, JSON.stringify({ blocked, ...(latest && { latest }) })];
}

// A page that you blocked is recognised when it comes back under another name.
async function markPage(env, install, site, on) {
  const { print, result } = (await readSeen(env, install)).sites[site] ?? {};
  if (!print || print.startsWith("short")) return; // short pages look too much alike
  if (on && result !== "good") await env.BLOCKS.put(`bad:${print}`, "1", { expirationTtl: 365 * 24 * 3600 });
  else if (!on) await env.BLOCKS.delete(`bad:${print}`);
}

async function ban(env, install, site, on) {
  const machine = (await machineOf(env, install)) || (await readBlock(env, install)).machine;
  const others = machine ? (await env.BLOCKS.get(`machine:${machine}`, "json")) ?? [] : [];
  if (on) {
    const { name, why = [], result } = (await readSeen(env, install)).sites[site] ?? {};
    const reasons = ["bad", "look"].includes(result) ? `${name}: ${why.join(", ")}` : name ?? "";
    const banned = { time: Date.now(), why: plain(reasons, 300) };
    await saveBlock(env, install, { ...(await readBlock(env, install)), banned });
    if (machine) await env.BLOCKS.put(`ban:${machine}`, JSON.stringify(banned));
    return;
  }
  if (machine) await env.BLOCKS.delete(`ban:${machine}`);
  for (const each of new Set([install, ...others])) {
    const block = await readBlock(env, each);
    if (!block.banned && !block.review?.[""]) continue;
    delete block.banned;
    if (block.review) delete block.review[""];
    await saveBlock(env, each, block);
  }
}

async function askToBan(env, install) {
  const machine = await machineOf(env, install);
  const installs = machine ? (await env.BLOCKS.get(`machine:${machine}`, "json"))?.length ?? 1 : 0;
  const many = installs > 1
    ? ` ⚠️ ${installs} installs have this ID. It can be one computer, or a whole classroom.`
    : "";
  return machine
    ? `The whole app stops there, also private projects.${many} Files stay. Press "Yes, ban it".`
    : 'It has an old version: only public sites and bots stop there. Press "Yes, ban it".';
}

const SOON = "within 15 minutes, if that computer is on";

async function press(env, ctx, { id, data, message }) {
  const [name, install, site] = String(data).split(" ");
  const known = Object.hasOwn(ACTIONS, name) && INSTALL.test(install);
  const aboutSite = name[0] === "s" || name[0] === "k";
  if (!known || (site && !SITE.test(site)) || (aboutSite && !site)) return;
  const say = (text, alert = false) =>
    telegram(env, "answerCallbackQuery", { callback_query_id: id, text: text.slice(0, 200), show_alert: alert });
  if (name === "k?") {
    await say("Looking at it…");
    ctx.waitUntil(checkAgain(env, install, site, message).catch(() => {}));
    return;
  }

  let rows = message.reply_markup?.inline_keyboard ?? [];
  const row = rows.find((buttons) => buttons.some((button) => button.callback_data === data)) ?? [];
  const pressed = row.find((button) => button.callback_data === data);
  // The button that replaces the pressed one keeps the words after its label.
  const suffix = pressed?.text.startsWith(ACTIONS[name][0]) ? pressed.text.slice(ACTIONS[name][0].length) : "";
  const replace = (...next) => {
    rows = rows.map((buttons) => buttons.flatMap((button) => (button.callback_data === data ? next : [button])));
  };
  const on = name[1] === "+";

  if (name === "b?") {
    replace(action("b+", install, site), action("bx", install, site));
    await say(await askToBan(env, install), true);
  } else if (name === "bx") {
    rows = rows.map((buttons) => buttons
      .filter((button) => !button.callback_data?.startsWith("bx "))
      .map((button) => (button.callback_data?.startsWith("b+ ") ? action("b?", install, site) : button)));
    await say("Nothing was changed.");
  } else if (name[0] === "b") {
    await ban(env, install, site, on);
    if (on && site) await markPage(env, install, site, true);
    replace(on ? action("b-", install, site) : action("b?", install, site));
    if (on) rows = rows.map((buttons) => buttons.filter((button) => !button.callback_data?.startsWith("bx ")));
    await say(on ? `Banned. The app stops there ${SOON}.` : `Unbanned. Everything comes back there ${SOON}.`, on);
  } else if (name === "r-") {
    const block = await readBlock(env, install);
    block.review = { ...block.review, [site]: "kept" };
    await saveBlock(env, install, block);
    rows = [];
    await say("It stays blocked. The app tells them.");
  } else {
    const block = await readBlock(env, install);
    if (name[0] === "c") block.computer = on;
    else if (on) {
      const open = row.find((button) => button.url)?.text.slice("Open ".length);
      const saved = (await readSeen(env, install)).sites[site]?.name;
      block.sites[site] = open || saved || suffix.trim() || "a site";
    } else delete block.sites[site];
    if (!on && block.review) delete block.review[site];
    await saveBlock(env, install, block);
    if (name[0] === "s") await markPage(env, install, site, on);
    replace(action(ACTIONS[name][1], install, site, suffix));
    await say(on ? `Blocked. It goes offline ${SOON}.` : `Unblocked. It can run again ${SOON}.`, on);
  }

  rows = rows.filter(([first]) => first && first.url !== ABUSE.url);
  const stopped = rows.flat().some((button) => /^[scb]- /.test(button.callback_data ?? ""));
  if (stopped && name !== "r-") rows.push([ABUSE]);
  await telegram(env, "editMessageReplyMarkup", {
    chat_id: message.chat.id,
    message_id: message.message_id,
    reply_markup: { inline_keyboard: rows },
  });
}

// --- Asking for another look ------------------------------------------------------------------
// Somebody whose site or computer was blocked can write to you from the app, one question
// at a time.

async function askReview(env, report) {
  const { install, machine } = report;
  const words = plain(report.text, 500);
  const site = SITE.test(report.site) ? report.site : "";
  if (!env.BLOCKS || !INSTALL.test(install) || !words) return [400, "Not a question."];
  const block = await readBlock(env, install);
  const banned = block.banned ?? (MACHINE.test(machine) && (await env.BLOCKS.get(`ban:${machine}`, "json")));
  const name = site ? block.sites[site] ?? (block.computer && plain(report.name, 60)) : "";
  if (site ? !name : !banned) return [409, "Nothing is blocked there."];
  const reviews = block.review ?? {};
  if (reviews[site] || Object.values(reviews).includes("open")) return [409, "You already asked."];
  const undo = site ? (block.sites[site] ? action("s-", install, site, ` ${plain(name, 30)}`) : action("c-", install))
    : action("b-", install);
  const { security } = await readTopics(env);
  const problem = await sendMessage(env, {
    text: `🙋 <b>Please look again</b>\n${site ? `Blocked: <b>${safe(name, 60)}</b>` : "This computer is banned."}`
      + `\n💬 ${safe(words, 500)}\n#pc_${install}`,
    buttons: [[undo, action("r-", install, site)]],
  }, security);
  if (problem) return [502, problem];
  // Your answer needs the computer, also when this is a new installation on it.
  const from = MACHINE.test(machine) ? { machine } : {};
  await saveBlock(env, install, { ...block, ...from, review: { ...reviews, [site]: "open" } });
  return [204, null];
}

async function listBlocks(env, here) {
  const { keys } = await env.BLOCKS.list({ prefix: "pc:", limit: 20 });
  const lines = [];
  const buttons = [];
  for (const { name } of keys) {
    const install = name.slice("pc:".length);
    const block = await readBlock(env, install);
    const names = Object.entries(block.sites);
    const what = [
      block.banned && "the whole computer is banned",
      block.computer && "every public site and bot",
      ...names.map(([, site]) => safe(site, 30)),
    ].filter(Boolean);
    if (!what.length) continue;
    lines.push(`#pc_${install}: ${what.join(", ")}`);
    if (block.banned) buttons.push([action("b-", install, "", ` …${install.slice(-4)}`)]);
    if (block.computer) buttons.push([action("c-", install, "", ` …${install.slice(-4)}`)]);
    for (const [key, site] of names) buttons.push([action("s-", install, key, ` ${plain(site, 30)}`)]);
  }
  const text = lines.length
    ? `🚫 <b>Blocked</b>\n${lines.join("\n")}`.slice(0, MAX_TEXT)
    : "Nothing is blocked.";
  await sendMessage(env, { text, buttons: buttons.slice(0, 50), silent: true }, here);
}

// Your own chat, or you yourself in a group. In a group, nobody else can press or set up.
function isOwner(env, { from, chat }) {
  const owner = env.TELEGRAM_CHAT_ID.trim();
  return [String(from?.id), String(chat?.id), `@${chat?.username}`].includes(owner);
}

async function fromTelegram(env, ctx, request) {
  // Comparing digests takes the same time for every wrong guess.
  const given = request.headers.get("X-Telegram-Bot-Api-Secret-Token") ?? "";
  const last = await env.BLOCKS?.get("webhook", "json");
  if (env.BLOCKS && !last?.secret) {
    // The first press after an update. Telegram sends it again, with the new secret.
    await canBlock(env, new URL(request.url).origin).catch(() => false);
    return [503, "Connected. Try again."];
  }
  if (!last || (await digest(given)) !== (await digest(last.secret))) {
    // If it was Telegram with an older secret, this gives it the right one.
    if (last && allowed("repair", 1, HOUR / 4)) await setWebhook(env, last).catch(() => {});
    await warn(env, "Someone who is not Telegram tried to press your buttons. It did not work.");
    return [403, "Only Telegram can use this address."];
  }
  const update = await request.json().catch(() => null);
  const { callback_query: pressed, message } = update ?? {};
  if (pressed) {
    if (!pressed.message || !isOwner(env, { from: pressed.from, chat: pressed.message.chat })) {
      const text = "Only the owner of this bot can do that.";
      if (pressed.id) await telegram(env, "answerCallbackQuery", { callback_query_id: pressed.id, text });
      return [200, "Ignored."];
    }
    await press(env, ctx, pressed);
    return [200, "Done."];
  }
  // Anyone can find and write to a bot. Only you may use it.
  if (!message?.chat || !isOwner(env, message)) return [200, "Ignored."];
  const text = message.text ?? "";
  const here = { chat_id: message.chat.id, message_thread_id: message.message_thread_id };
  const setup = text.match(/^\/setup(?:_(users|projects|security))?(?:@\w+)?\s*$/);
  const made = message.forum_topic_created;
  if (setup || (made && TOPICS.some(([, words]) => words.test(made.name)))) {
    await learnTopic(env, message, setup?.[1]);
  } else if (/^\/blocked\b/.test(text)) await listBlocks(env, here);
  else if (/^\/(start|help)\b/.test(text)) {
    const help = "I tell you when someone puts a site online.\n/blocked – what you blocked\n"
      + "/setup – choose the topic for each kind of message";
    await sendMessage(env, { text: help, silent: true }, here);
  }
  return [200, "Done."];
}

async function receive(request, env, ctx) {
  const length = Number(request.headers.get("Content-Length"));
  if (!(length > 0 && length <= MAX_BODY)) return [400, "Not a report."];
  const report = await request.json().catch(() => null);
  if (typeof report !== "object" || report === null || Array.isArray(report)) {
    return [400, "Not a report."];
  }
  const sender = request.headers.get("CF-Connecting-IP");
  const slow = [429, "Too many reports. Try again in a minute."];
  if (report.check === true) {
    if (sender && !allowed(`? ${sender}`, QUESTIONS_PER_SENDER)) return slow;
    return verdict(env, report);
  }
  if (report.review === true) {
    if (!allowed(`r ${sender}`, REVIEWS_PER_SENDER, HOUR) || !allowed("everyone", MESSAGES_PER_MINUTE)) return slow;
    return askReview(env, report);
  }
  // Cloudflare guesses where a connection comes from.
  const where = place(request.cf?.country, request.cf?.city);
  const origin = new URL(request.url).origin;
  if (report.hello === true) {
    if (sender && !allowed(`hi ${sender}`, HELLOS_PER_SENDER)) return slow;
    try {
      await canBlock(env, origin).catch(() => false);
      const user = await aboutUser(env, { ...report, sites: undefined }, where, sender, request.cf);
      if (!user) return verdict(env, report).catch(() => [204, null]);
      if (!allowed("new users", NEW_USERS_PER_HOUR, HOUR)) return slow;
      if (!allowed("everyone", MESSAGES_PER_MINUTE)) return slow;
      const problem = await tellUser(env, user, await readTopics(env).catch(() => ({})));
      return problem ? [502, problem] : verdict(env, report).catch(() => [204, null]);
    } catch {
      return [502, "Telegram or the storage did not answer."];
    }
  }
  // Any error answer makes the app send the report again a few minutes later.
  if (sender && !allowed(`! ${sender}`, MESSAGES_PER_SENDER)) {
    await warn(env, `One sender sends too many reports${where && ` (${where})`}. I slowed it down.`);
    return slow;
  }
  if (!allowed("everyone", MESSAGES_PER_MINUTE)) return slow;
  try {
    const message = summarize(report, where);
    const sites = Array.isArray(report.sites) ? report.sites.filter(Boolean).slice(0, 200) : [];
    const known = { ...report, sites };
    const ready = await canBlock(env, origin).catch(() => false);
    const topics = await readTopics(env).catch(() => ({}));
    if (ready) {
      const news = sites.filter((site) => site.event !== "same");
      await addBlockButtons(env, message, known.install, news.length ? news : sites).catch(() => {});
    }
    const user = env.BLOCKS && (await aboutUser(env, known, where, sender, request.cf).catch(() => null));
    const stopped = sites.some((site) => site.event === "blocked");
    const [problem] = await Promise.all([
      sendMessage(env, message, stopped ? topics.security : topics.projects),
      user && allowed("new users", NEW_USERS_PER_HOUR, HOUR) && tellUser(env, user, topics).catch(() => {}),
    ]);
    if (problem) return [502, problem];
    // The app does not wait for this. It takes some seconds.
    ctx.waitUntil(checkSites(env, known.install, sites, topics, ready).catch(() => {}));
  } catch {
    // The error text can hold the address, and the address holds the token.
    return [502, "Telegram did not answer."];
  }
  // The message arrived, so a storage problem must not make the app send it again.
  return verdict(env, report).catch(() => [204, null]);
}

export default {
  async fetch(request, env, ctx) {
    const missing = SECRETS.filter((name) => !env[name]?.trim());
    let answer = [405, "Send reports with POST."];
    try {
      if (missing.length) {
        answer = [503, `Almost ready. Add this in Cloudflare: ${missing.join(", ")}.`];
      } else if (request.method === "POST") {
        const fromButton = new URL(request.url).pathname === "/telegram";
        answer = await (fromButton ? fromTelegram(env, ctx, request) : receive(request, env, ctx));
      } else if (request.method === "GET" || request.method === "HEAD") {
        // Opening this page also connects the buttons and your topics.
        await canBlock(env, new URL(request.url).origin).catch(() => false);
        answer = [200, "SpeiiHosting relay is running."];
      }
    } catch {
      answer = [503, "Storage did not answer. Try again."];
    }
    const [status, text] = answer;
    return new Response(text && `${text}\n`, { status });
  },
};
