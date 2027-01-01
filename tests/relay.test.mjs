// The Cloudflare version of the Telegram relay, with a pretend Telegram.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { afterEach, test } from 'node:test';
import relay, { place, summarize } from '../telegram-relay/cloudflare/worker.js';

// tests/test_reporting.py checks relay.py with the same messages.
const messages = JSON.parse(readFileSync(new URL('relay-messages.json', import.meta.url)));

const TOKEN = '123:very-secret';
const env = { TELEGRAM_BOT_TOKEN: ` ${TOKEN}\n`, TELEGRAM_CHAT_ID: '42 ' };
const site = { name: 'shop', type: 'frontend', url: 'https://a.example', api: '/api', online: true };
const report = { version: '1', system: 'Windows 11', install: 'abc', sites: [site] };
const realFetch = globalThis.fetch;
const realNow = Date.now;

afterEach(() => {
  globalThis.fetch = realFetch;
  Date.now = realNow;
});

function telegram(answer = () => Response.json({ ok: true })) {
  const sent = [];
  globalThis.fetch = async (url, options) => {
    const body = JSON.parse(options.body);
    sent.push({ ...body, url, webhook: body.url });
    return answer();
  };
  return sent;
}

async function call(body, settings = env) {
  const options = body === undefined ? {} : {
    method: 'POST',
    body,
    headers: { 'Content-Length': String(Buffer.byteLength(body)) },
  };
  const response = await relay.fetch(new Request('https://relay.example/report', options), settings);
  return [response.status, await response.text()];
}

for (const { about, where, report: body, ...expected } of messages) {
  test(`message: ${about}`, () => assert.deepEqual(summarize(body, where), expected));
}

test('the place has a flag, and a city when it is known', () => {
  assert.equal(place('KH', 'Phnom Penh'), '🇰🇭 Phnom Penh, Cambodia');
  assert.equal(place('KH'), '🇰🇭 Cambodia');
  assert.equal(place('SG', 'Singapore'), '🇸🇬 Singapore');
  for (const unknown of ['XX', 'T1', '', undefined]) assert.equal(place(unknown, 'x'), '');
});

test('a report reaches the right chat', async () => {
  const sent = telegram();
  assert.deepEqual(await call(JSON.stringify(report)), [204, '']);
  assert.equal(sent[0].url, `https://api.telegram.org/bot${TOKEN}/sendMessage`);
  assert.equal(sent[0].chat_id, '42');
  assert.equal(sent[0].parse_mode, 'HTML');
  assert.match(sent[0].text, /https:\/\/a\.example\/api/);
  assert.deepEqual(sent[0].reply_markup.inline_keyboard, [[{ text: 'Open shop', url: site.url }]]);
});

test('it says what is missing until both secrets are set', async () => {
  const sent = telegram();
  const [status, text] = await call(undefined, { TELEGRAM_CHAT_ID: '42' });
  assert.equal(status, 503);
  assert.match(text, /TELEGRAM_BOT_TOKEN\.$/m);
  assert.equal((await call(JSON.stringify(report), {}))[0], 503);
  assert.deepEqual(await call(undefined), [200, 'SpeiiHosting relay is running.\n']);
  assert.equal(sent.length, 0);
});

test('a Telegram problem is reported without showing the token', async () => {
  telegram(() => Response.json({ description: 'Bad Request: chat not found' }, { status: 400 }));
  assert.deepEqual(await call(JSON.stringify(report)), [
    502, 'Telegram said: Bad Request: chat not found\n',
  ]);
  telegram(() => { throw new Error(`cannot reach https://api.telegram.org/bot${TOKEN}/x`); });
  const [status, text] = await call(JSON.stringify(report));
  assert.equal(status, 502);
  assert.ok(!text.includes('secret'));
});

test('other data is refused, and long or broken text still arrives', async () => {
  const sent = telegram();
  for (const body of ['', 'hello', '[1]', 'null', JSON.stringify('x'.repeat(256 * 1024))]) {
    assert.equal((await call(body))[0], 400);
  }
  assert.equal(sent.length, 0);
  const sites = Array(60).fill({ ...site, name: '🌿'.repeat(50) });
  assert.equal((await call(JSON.stringify({ sites: [null, ...sites] })))[0], 204);
  assert.ok(sent[0].text.length <= 4096 && sent[0].text.isWellFormed());
  assert.match(sent[0].text, /… and \d+ more\n/);
  assert.equal(sent[0].text.split('<b>').length, sent[0].text.split('</b>').length);
});

test('a flood is slowed down and passes again after a minute', async () => {
  const sent = telegram();
  let now = realNow() + 3_600_000;
  Date.now = () => now;
  const answers = [];
  for (let n = 0; n < 25; n++) answers.push((await call(JSON.stringify(report)))[0]);
  assert.equal(answers.filter((status) => status === 204).length, 20);
  assert.equal(answers.at(-1), 429);
  assert.equal(sent.length, 20);
  now += 61_000;
  assert.equal((await call(JSON.stringify(report)))[0], 204);
});

// --- Block buttons, with a pretend Cloudflare storage ---

const PC = '0123456789abcdef';
const origin = 'https://relay.example';

function blocking() {
  const saved = new Map();
  const BLOCKS = {
    get: async (key, type) => (type === 'json' ? JSON.parse(saved.get(key) ?? 'null') : saved.get(key) ?? null),
    put: async (key, value) => void saved.set(key, value),
    delete: async (key) => void saved.delete(key),
    list: async ({ prefix }) => ({ keys: [...saved.keys()].filter((key) => key.startsWith(prefix)).map((name) => ({ name })) }),
  };
  // A new token for each test, because the program remembers that it told Telegram.
  const settings = { ...env, TELEGRAM_BOT_TOKEN: `t${Math.random()}`, BLOCKS };
  const sent = telegram();
  const calls = (method) => sent.filter(({ url }) => url.endsWith(`/${method}`));
  const secret = () => calls('setWebhook')[0].secret_token;
  const fromTelegram = async (update, token = secret()) => {
    const response = await relay.fetch(new Request(`${origin}/telegram`, {
      method: 'POST',
      body: JSON.stringify(update),
      headers: { 'X-Telegram-Bot-Api-Secret-Token': token },
    }), settings);
    return response.status;
  };
  const withButtons = () => calls('sendMessage').filter((each) => each.reply_markup.inline_keyboard.length);
  const message = () => {
    const keyboard = (calls('editMessageReplyMarkup').at(-1) ?? withButtons().at(-1)).reply_markup;
    return { message_id: 7, chat: { id: 42 }, reply_markup: keyboard };
  };
  const find = (label) => message().reply_markup.inline_keyboard.flat().find(({ text }) => text.startsWith(label));
  const press = (label, chat = 42, token) => fromTelegram({
    callback_query: {
      id: '1', from: { id: chat }, data: find(label).callback_data, message: { ...message(), chat: { id: chat } },
    },
  }, token);
  const ask = async (install = PC) => {
    const [status, text] = await call(JSON.stringify({ check: true, install }), settings);
    return status === 200 ? JSON.parse(text).blocked : status;
  };
  const tell = (changes = {}) => call(JSON.stringify({ ...report, install: PC, ...changes }), settings);
  return { saved, settings, calls, secret, fromTelegram, press, find, ask, tell };
}

test('a press blocks a site, and another press allows it again', async () => {
  const { press, find, ask, tell, calls, saved } = blocking();
  assert.equal((await tell())[0], 200);
  assert.deepEqual(calls('setWebhook')[0].allowed_updates, ['callback_query', 'message']);
  assert.equal(calls('setWebhook')[0].webhook, `${origin}/telegram`);
  assert.deepEqual(await ask(), { computer: false, sites: [] });
  await press('🚫 Block');
  // The same key as blocks.site_key("shop") in the app.
  assert.deepEqual(await ask(), { computer: false, sites: ['8d9001d32c6a703d'] });
  assert.deepEqual(await ask('ffffffffffffffff'), { computer: false, sites: [] });
  assert.ok(find('📨 Report to Cloudflare'));
  await press('↩️ Unblock');
  assert.deepEqual(await ask(), { computer: false, sites: [] });
  assert.ok(!find('📨') && find('🚫 Block'));
  assert.ok(![...saved.keys()].some((key) => key.startsWith('pc:')));
  await press('⛔ Block this computer');
  assert.deepEqual(await ask(), { computer: true, sites: [] });
  await tell();
  assert.equal(calls('setWebhook').length, 1);
});

test('only Telegram and only your own chat can press a button', async () => {
  const { press, ask, tell, fromTelegram, secret, settings } = blocking();
  await tell();
  assert.equal(await press('⛔', 42, 'guess'), 403);
  assert.equal(await press('⛔', 42, ''), 403);
  assert.equal(await press('⛔', 666), 200); // a stranger who found the bot
  for (const data of ['c+', 'c+ x', `s+ ${PC}`, `s+ ${PC} ../../x`, `toString ${PC}`, null]) {
    await fromTelegram({ callback_query: { id: '1', data, message: { message_id: 1, chat: { id: 42 } } } });
  }
  await fromTelegram({});
  assert.deepEqual(await ask(), { computer: false, sites: [] });
  assert.ok(!secret().includes(settings.TELEGRAM_BOT_TOKEN));
});

test('/blocked lists everything with a button to undo it', async () => {
  const { press, ask, tell, calls, fromTelegram, find } = blocking();
  const list = () => fromTelegram({ message: { chat: { id: 42 }, text: '/blocked' } });
  await tell();
  await list();
  assert.match(calls('sendMessage').at(-1).text, /Nothing is blocked/);
  await tell();
  await press('🚫 Block');
  await list();
  const { text, reply_markup: { inline_keyboard: [[undo]] } } = calls('sendMessage').at(-1);
  assert.match(text, new RegExp(`#pc_${PC}: shop`));
  assert.equal(undo.text, '↩️ Unblock shop');
  await fromTelegram({ callback_query: { id: '1', data: undo.callback_data, message: { message_id: 9, chat: { id: 42 }, reply_markup: { inline_keyboard: [[undo]] } } } });
  assert.equal(find('🚫').text, '🚫 Block shop');
  assert.deepEqual(await ask(), { computer: false, sites: [] });
});

test('the message about a blocked site has a button to allow it again', async () => {
  const { tell, calls } = blocking();
  await tell({ sites: [{ ...site, online: false, event: 'blocked' }] });
  const { text, reply_markup } = calls('sendMessage')[0];
  assert.match(text, /🚫 Blocked and offline/);
  assert.deepEqual(reply_markup.inline_keyboard.flat().map((button) => button.text), ['↩️ Unblock shop']);
});

test('without the storage everything else works, and a storage problem says so', async () => {
  const sent = telegram();
  const plain = { ...env };
  assert.deepEqual(await call(JSON.stringify({ ...report, install: PC }), plain), [204, '']);
  assert.deepEqual(sent[0].reply_markup.inline_keyboard, [[{ text: 'Open shop', url: site.url }]]);
  assert.deepEqual(await call(JSON.stringify({ check: true, install: PC }), plain), [204, '']);
  const fail = async () => { throw new Error('quota'); };
  const broken = { ...env, BLOCKS: { get: fail, put: fail } };
  assert.equal((await call(JSON.stringify({ check: true, install: PC }), broken))[0], 503);
  assert.deepEqual(await call(JSON.stringify({ ...report, install: PC }), broken), [204, '']);
});

test('one sender cannot use up the share of everybody else', async () => {
  telegram();
  let now = realNow() + 7_200_000;
  Date.now = () => now;
  const from = async (ip, body = report) => (await relay.fetch(new Request(`${origin}/report`, {
    method: 'POST',
    body: JSON.stringify(body),
    headers: { 'Content-Length': '99', 'CF-Connecting-IP': ip },
  }), env)).status;
  const answers = [];
  for (let n = 0; n < 30; n++) answers.push(await from('192.0.2.1'));
  assert.equal(answers.filter((status) => status === 204).length, 8);
  assert.equal(await from('192.0.2.2'), 204);
  assert.equal(await from('192.0.2.1', { check: true, install: PC }), 204);
  now += 61_000;
  assert.equal(await from('192.0.2.1'), 204);
});

// --- Topics ---

const GROUP = -1001;
const inTopic = (message_thread_id, more) => ({
  message: { chat: { id: GROUP }, from: { id: 42 }, is_topic_message: true, message_thread_id, ...more },
});
const where = (each) => [each.chat_id, each.message_thread_id];

async function withTopics() {
  const all = blocking();
  const page = () => relay.fetch(new Request(`${origin}/`), all.settings);
  await page(); // opening the page connects the bot
  // Telegram repeats these waiting events, all at once.
  await Promise.all([[2, 'User Info'], [5, 'User Project and Service'], [8, 'Security'], [9, 'Chat']]
    .map(([id, name]) => all.fromTelegram(inTopic(id, { forum_topic_created: { name } }))));
  return { ...all, page };
}

test('the bot learns the topics by itself and sends each kind of message to its own', async () => {
  const { calls, tell, page } = await withTopics();
  await page();
  assert.equal(calls('setWebhook').length, 1);
  // They are sent at the same time, so they can arrive in any order.
  assert.deepEqual(new Map(calls('sendMessage').map((each) => [where(each)[1], each.text])), new Map([
    [2, '✅ Information about users will come here.'],
    [5, '✅ Projects and services will come here.'],
    [8, '✅ Security alerts will come here.'],
  ]));
  const since = () => calls('sendMessage').slice(3);
  await tell({ computer: 'ASUS TUF', sites: [{ ...site, event: 'new', title: 'ABA Bank | Login' }] });
  const [project, danger, user] = [5, 8, 2].map((topic) => since().find((each) => where(each)[1] === topic));
  assert.equal(since().length, 3);
  assert.deepEqual(where(project), [GROUP, 5]);
  assert.match(project.text, /New site online/);
  assert.deepEqual(where(danger), [GROUP, 8]);
  assert.match(danger.text, /Please check this[^]*Words: aba, bank, login/);
  assert.ok(danger.reply_markup.inline_keyboard[0].some(({ text }) => text === '🚫 Block'));
  assert.deepEqual(where(user), [GROUP, 2]);
  assert.match(user.text, /New user[^]*ASUS TUF[^]*Windows 11[^]*1 public site online[^]*#pc_0123/);
  // The same user again is not news, and neither is the same site.
  await tell({ computer: 'ASUS TUF', sites: [{ ...site, event: 'same', title: 'ABA Bank | Login' }] });
  assert.equal(since().length, 4);
  await tell({ computer: 'ASUS TUF', version: '2', sites: [{ ...site, event: 'same' }] });
  assert.match(since().at(-1).text, /User updated[^]*SpeiiHosting 2/);
  await tell({ computer: 'ASUS TUF', version: '2', sites: [{ ...site, online: false, event: 'blocked' }] });
  assert.deepEqual(where(since().at(-1)), [GROUP, 8]);
});

test('ordinary words do not raise an alarm', async () => {
  const { calls, tell } = await withTopics();
  for (const name of ['database', 'swing-dance', 'my-first-website', 'sussex', 'kabab']) {
    await tell({ sites: [{ ...site, name, event: 'new', title: 'My portfolio' }] });
  }
  assert.ok(!calls('sendMessage').some(({ text }) => text.includes('Please check')));
});

test('/setup chooses a topic, and a lost topic falls back to your own chat', async () => {
  const { calls, tell, fromTelegram } = await withTopics();
  const last = () => calls('sendMessage').at(-1);
  await fromTelegram(inTopic(9, { text: '/setup' }));
  assert.match(last().text, /\/setup_users/);
  await fromTelegram(inTopic(9, { text: '/setup_projects@speii_bot' }));
  assert.match(last().text, /✅ Projects/);
  // Somebody else in the group cannot move them or press a button.
  await fromTelegram(inTopic(1, { text: '/setup_projects', from: { id: 7 } }));
  await tell();
  const project = calls('sendMessage').find((each) => each.text.includes('a.example'));
  assert.deepEqual(where(project), [GROUP, 9]);
  const data = project.reply_markup.inline_keyboard[0][1].callback_data;
  const pressed = (id) => fromTelegram({
    callback_query: { id: '1', from: { id }, data, message: { message_id: 1, chat: { id: GROUP }, reply_markup: project.reply_markup } },
  });
  await pressed(7);
  assert.match(calls('answerCallbackQuery').at(-1).text, /Only the owner/);
  await pressed(42);
  assert.match(calls('answerCallbackQuery').at(-1).text, /^Blocked/);

  const good = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    await good(url, options);
    return JSON.parse(options.body).chat_id === GROUP
      ? Response.json({ description: 'Bad Request: message thread not found' }, { status: 400 })
      : Response.json({ ok: true });
  };
  assert.equal((await tell())[0], 200);
  assert.deepEqual(where(last()), ['42', undefined]);
});

test('an attack on the relay is told once, in the security topic', async () => {
  const { calls, fromTelegram } = await withTopics();
  Date.now = () => realNow() + 20_000_000;
  for (let n = 0; n < 3; n++) assert.equal(await fromTelegram({}, 'guess'), 403);
  const warnings = calls('sendMessage').filter(({ text }) => text.startsWith('⚠️'));
  assert.equal(warnings.length, 1);
  assert.deepEqual(where(warnings[0]), [GROUP, 8]);
});

test('a new install is told once, with its IP address and place', async () => {
  const { calls, settings, saved } = await withTopics();
  const hello = async (changes = {}, ip = '203.0.113.7', at = { latitude: '11.56250', longitude: '104.91600' }) => {
    const body = JSON.stringify({ hello: true, install: PC, version: '1', system: 'Windows 11', computer: 'ASUS TUF', ...changes });
    const request = new Request(`${origin}/report`, {
      method: 'POST', body, headers: { 'Content-Length': String(body.length), 'CF-Connecting-IP': ip },
    });
    Object.defineProperty(request, 'cf', { value: { country: 'KH', city: 'Phnom Penh', ...at } });
    return (await relay.fetch(request, settings)).status;
  };
  const told = () => calls('sendMessage').slice(3);
  const good = globalThis.fetch;
  globalThis.fetch = async () => Response.json({ description: 'down' }, { status: 500 });
  assert.equal(await hello(), 502); // the app tries again
  globalThis.fetch = good;
  assert.equal(await hello(), 204);
  assert.equal(await hello(), 204);
  assert.equal(told().length, 1);
  assert.deepEqual(where(told()[0]), [GROUP, 2]);
  assert.match(told()[0].text, /New user[^]*Installed[^]*ASUS TUF[^]*Phnom Penh, Cambodia[^]*IP <code>203\.0\.113\.7<\/code>/);
  assert.ok(![...saved.values()].some((value) => value.includes('203.0.113.7')));
  assert.deepEqual(told()[0].reply_markup.inline_keyboard.flat().map(({ url }) => url), [
    'https://www.google.com/maps/@?api=1&map_action=map&center=11.56%2C104.92&zoom=11',
  ]);
  assert.equal(await hello({ version: '2' }, '2001:db8::1', {}), 204); // no place known, no button
  assert.deepEqual(told()[1].reply_markup.inline_keyboard, []);
  assert.match(told()[1].text, /User updated[^]*2001:db8::1/);
  assert.equal(await hello({ install: '<b>' }), 204);
  assert.equal(told().length, 2);
});

test('a bot can be opened when it has a public name, and blocked when it has none', async () => {
  const { calls, tell, press, ask } = await withTopics();
  const bot = { name: 'my-telegram-bot', type: 'bot', framework: 'Python', online: true, event: 'new' };
  const sent = () => calls('sendMessage').slice(3);
  await tell({ sites: [
    { ...bot, url: 'https://t.me/myshop_bot' },
    { ...bot, name: 'discord-helper', url: null },
    { ...bot, name: 'quiet', url: null, event: 'same' },
  ] });
  assert.deepEqual(sent()[0].reply_markup.inline_keyboard.map((row) => row.map(({ text }) => text)), [
    ['Open my-telegram-bot', '🚫 Block'],
    ['🚫 Block discord-helper'],
    ['⛔ Block this computer'],
  ]);
  const texts = sent().map(({ text }) => text);
  assert.ok(!texts.some((text) => text.includes('Please check'))); // "telegram" is normal for a bot
  assert.ok(texts.some((text) => /New user[^]*🤖 3 bots running/.test(text)));
  await press('🚫 Block discord-helper');
  assert.equal((await ask()).sites.length, 1);
  await tell({ sites: [{ ...bot, name: 'discord-helper', online: false, event: 'blocked' }] });
  assert.match(sent().at(-1).text, /🚫 Blocked and stopped/);
  assert.equal(sent().at(-1).reply_markup.inline_keyboard[0][0].text, '↩️ Unblock discord-helper');
});
