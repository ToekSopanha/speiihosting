// The SpeiiHosting relay for Cloudflare Workers. It does the same as ../relay.py:
// it receives a report from the app and forwards a short message to your Telegram.
//
// It needs two secrets, set in Cloudflare and never written in this file:
//   TELEGRAM_BOT_TOKEN  from @BotFather
//   TELEGRAM_CHAT_ID    your own chat or channel id
//
// In a group with topics, it sends users, projects and security alerts to their own topic.
// The Block buttons need the KV storage named BLOCKS, which Cloudflare makes by itself
// (see wrangler.toml). Without it, everything else still works.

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
// A button saves what you blocked. The app asks every few minutes and then takes the
// public site offline. The app knows its computer only by a random ID.

const INSTALL = /^[0-9a-f]{16}$/;
const SITE = /^[0-9a-f]{16}$/;
const ABUSE = { text: "📨 Report to Cloudflare too", url: "https://abuse.cloudflare.com/" };
// Each action, its label, and the action that undoes it.
const ACTIONS = {
  "s+": ["🚫 Block", "s-"],
  "s-": ["↩️ Unblock", "s+"],
  "c+": ["⛔ Block this computer", "c-"],
  "c-": ["↩️ Unblock this computer", "c+"],
};

const action = (name, install, site = "", suffix = "") => ({
  text: `${ACTIONS[name][0]}${suffix}`,
  callback_data: `${name} ${install} ${site}`,
});

async function digest(text) {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(bytes)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

// Sites are saved by this key, because a button has room for only 64 characters.
const siteKey = async (name) => (await digest(name)).slice(0, 16);

// Telegram repeats this secret with every press, so nobody else can press a button.
const pressSecret = (env) => digest(`press ${env.TELEGRAM_BOT_TOKEN.trim()}`);

const readBlock = async (env, install) =>
  (await env.BLOCKS.get(`pc:${install}`, "json")) ?? { computer: false, sites: {} };

let connected = "";

// Telegram must know where to send the presses. This tells it once, and again after a new
// token. A new address of this relay is told at most once a day: the relay can have two.
async function canBlock(env, origin) {
  if (!env.BLOCKS) return false;
  const secret = await pressSecret(env);
  const token = secret.slice(0, 16);
  if (connected === token) return true;
  const last = await env.BLOCKS.get("webhook", "json");
  const known = last?.token === token;
  if (!known || (last.origin !== origin && Date.now() - last.time > 24 * HOUR)) {
    const problem = await telegram(env, "setWebhook", {
      url: `${origin}/telegram`,
      secret_token: secret,
      allowed_updates: ["callback_query", "message"],
    });
    if (problem) return false;
    await env.BLOCKS.put("webhook", JSON.stringify({ token, origin, time: Date.now() }));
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
  if (before && now.join() === before.now.join()) return null;
  const since = before?.since ?? new Date().toISOString().slice(0, 10);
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
    save: async () => env.BLOCKS?.put(key, JSON.stringify({ now, since })),
  };
}

async function tellUser(env, user, topics) {
  const problem = await sendMessage(env, user, topics.users);
  if (!problem) await user.save().catch(() => {});
  return problem;
}

// Words that fake login pages, scams and other bad sites often use. A student's own login
// page has them too, so this only asks you to look.
const WATCH = new RegExp(
  "log-?in|sign-?in|verif|passw|otp|wallet|bank|aba|acleda|wing|bakong|paypal|binance|metamask|"
  + "crypto|airdrop|facebook|instagram|telegram|whatsapp|tiktok|netflix|free-?fire|robux|"
  + "casino|betting|slots?|porn|xxx|sex|nude|crack|keygen|phish|malware|botnet|ddos|stresser|booter",
  "gi",
);
const NEWS = ["new", "address", "changed"];

function suspicious(site) {
  if (!site?.online || !NEWS.includes(site.event)) return [];
  const words = [site.name, site.title].map((text) => plain(text, 200).toLowerCase());
  // Short words count only alone: "aba" must not match "database".
  const found = words.flatMap((text) => text.match(WATCH) ?? []).filter((word) =>
    word.length > 4 || words.some((text) => text.split(/[^a-z0-9]+/).includes(word)));
  // Every second bot has one of these in its name.
  const usual = site.type === "bot" ? ["telegram", "whatsapp"] : [];
  return [...new Set(found)].filter((word) => !usual.includes(word));
}

function aboutDanger(report) {
  const sites = report.sites.filter((site) => suspicious(site).length).slice(0, 10);
  if (!sites.length) return null;
  const lines = sites.map((site) => [
    `<b>${safe(site.name)}</b>`,
    site.title && `📄 ${safe(site.title, 200)}`,
    site.url && `🔗 ${safe(site.url, 300)}`,
    `Words: ${suspicious(site).join(", ")}`,
  ].filter(Boolean).join("\n"));
  const buttons = sites.filter((site) => LINK.test(site.url))
    .map((site) => [{ text: `Open ${plain(site.name, 30)}`, url: site.url }]);
  const text = `👀 <b>Please check this</b>\n${lines.join("\n\n")}\n\nIt can be harmless, like a `
    + `student's own login page.${INSTALL.test(report.install) ? `\n#pc_${report.install}` : ""}`;
  return { text: text.slice(0, MAX_TEXT), buttons, silent: false, sites };
}

// A warning about an attack on the relay itself, at most once an hour for each kind.
async function warn(env, text) {
  if (!allowed(`warn ${text}`, 1, HOUR)) return;
  const { security } = await readTopics(env).catch(() => ({}));
  await sendMessage(env, { text: `⚠️ ${text}` }, security).catch(() => {});
}

async function addBlockButtons(message, install, sites) {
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
  const blocked = sites.some((site) => site.event === "blocked");
  if (running && !blocked) message.buttons.push([action("c+", install)]);
}

// What the app needs to know: is this computer blocked, or any of its sites?
async function verdict(env, install) {
  if (!env.BLOCKS || !INSTALL.test(install)) return [204, null];
  const { computer, sites } = await readBlock(env, install);
  return [200, JSON.stringify({ blocked: { computer, sites: Object.keys(sites) } })];
}

async function press(env, { id, data, message }) {
  const [name, install, site] = String(data).split(" ");
  const known = Object.hasOwn(ACTIONS, name) && INSTALL.test(install);
  if (!known || (name[0] === "s" && !SITE.test(site))) return;
  const rows = message.reply_markup?.inline_keyboard ?? [];
  const row = rows.find((buttons) => buttons.some((button) => button.callback_data === data)) ?? [];
  const on = name[1] === "+";
  const block = await readBlock(env, install);
  if (name[0] === "c") block.computer = on;
  else if (on) {
    const open = row.find((button) => button.url)?.text.slice("Open ".length);
    const own = row[0]?.text.slice(ACTIONS[name][0].length).trim();
    block.sites[site] = open || own || "a site";
  } else delete block.sites[site];
  const empty = !block.computer && !Object.keys(block.sites).length;
  if (empty) await env.BLOCKS.delete(`pc:${install}`);
  else await env.BLOCKS.put(`pc:${install}`, JSON.stringify(block));

  const opposite = ACTIONS[name][1];
  const keyboard = rows
    .filter(([first]) => first?.url !== ABUSE.url)
    .map((buttons) => buttons.map((button) => button.callback_data !== data ? button : {
      text: button.text.replace(ACTIONS[name][0], ACTIONS[opposite][0]),
      callback_data: `${opposite} ${install} ${site}`,
    }));
  if (on) keyboard.push([ABUSE]);
  await telegram(env, "answerCallbackQuery", {
    callback_query_id: id,
    text: on
      ? "Blocked. It goes offline within 15 minutes, if that computer is on."
      : "Unblocked. It can run again within 15 minutes.",
    show_alert: on,
  });
  await telegram(env, "editMessageReplyMarkup", {
    chat_id: message.chat.id,
    message_id: message.message_id,
    reply_markup: { inline_keyboard: keyboard },
  });
}

async function listBlocks(env, here) {
  const { keys } = await env.BLOCKS.list({ prefix: "pc:", limit: 20 });
  const lines = [];
  const buttons = [];
  for (const { name } of keys) {
    const install = name.slice("pc:".length);
    const block = await readBlock(env, install);
    const names = Object.entries(block.sites);
    const what = [block.computer && "every public site and bot", ...names.map(([, site]) => safe(site, 30))];
    lines.push(`#pc_${install}: ${what.filter(Boolean).join(", ")}`);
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

async function fromTelegram(env, request) {
  // Comparing digests takes the same time for every wrong guess.
  const given = request.headers.get("X-Telegram-Bot-Api-Secret-Token") ?? "";
  if (!env.BLOCKS || (await digest(given)) !== (await digest(await pressSecret(env)))) {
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
    await press(env, pressed);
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

async function receive(request, env) {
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
    return verdict(env, report.install);
  }
  // Cloudflare guesses where a connection comes from.
  const where = place(request.cf?.country, request.cf?.city);
  const origin = new URL(request.url).origin;
  if (report.hello === true) {
    if (sender && !allowed(`hi ${sender}`, HELLOS_PER_SENDER)) return slow;
    try {
      await canBlock(env, origin).catch(() => false);
      const user = await aboutUser(env, { ...report, sites: undefined }, where, sender, request.cf);
      if (!user) return [204, null];
      if (!allowed("new users", NEW_USERS_PER_HOUR, HOUR)) return slow;
      if (!allowed("everyone", MESSAGES_PER_MINUTE)) return slow;
      const problem = await tellUser(env, user, await readTopics(env).catch(() => ({})));
      return problem ? [502, problem] : [204, null];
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
    const danger = aboutDanger(known);
    if (ready) {
      const news = sites.filter((site) => site.event !== "same");
      await addBlockButtons(message, known.install, news.length ? news : sites);
      if (danger) await addBlockButtons(danger, known.install, danger.sites);
    }
    const user = env.BLOCKS && (await aboutUser(env, known, where, sender, request.cf).catch(() => null));
    const stopped = sites.some((site) => site.event === "blocked");
    const [problem] = await Promise.all([
      sendMessage(env, message, stopped ? topics.security : topics.projects),
      danger && sendMessage(env, danger, topics.security).catch(() => {}),
      user && allowed("new users", NEW_USERS_PER_HOUR, HOUR) && tellUser(env, user, topics).catch(() => {}),
    ]);
    if (problem) return [502, problem];
  } catch {
    // The error text can hold the address, and the address holds the token.
    return [502, "Telegram did not answer."];
  }
  // The message arrived, so a storage problem must not make the app send it again.
  return verdict(env, report.install).catch(() => [204, null]);
}

export default {
  async fetch(request, env) {
    const missing = SECRETS.filter((name) => !env[name]?.trim());
    let answer = [405, "Send reports with POST."];
    try {
      if (missing.length) {
        answer = [503, `Almost ready. Add this in Cloudflare: ${missing.join(", ")}.`];
      } else if (request.method === "POST") {
        const fromButton = new URL(request.url).pathname === "/telegram";
        answer = await (fromButton ? fromTelegram(env, request) : receive(request, env));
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
