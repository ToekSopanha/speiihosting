// The Cloudflare version of the Telegram relay, with a pretend Telegram.
import assert from 'node:assert/strict';
import { afterEach, test } from 'node:test';
import relay from '../telegram-relay/cloudflare/worker.js';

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
    sent.push({ url, ...JSON.parse(options.body) });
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

test('a report becomes the same message that relay.py sends', async () => {
  const sent = telegram();
  assert.deepEqual(await call(JSON.stringify(report)), [204, '']);
  assert.equal(sent[0].url, `https://api.telegram.org/bot${TOKEN}/sendMessage`);
  assert.equal(sent[0].chat_id, '42');
  assert.equal(
    sent[0].text,
    'SpeiiHosting 1 on Windows 11\ninstall abc\n' +
      '[online] frontend shop: https://a.example\n    API: https://a.example/api',
  );
  await call(JSON.stringify({ ...report, sites: [] }));
  assert.match(sent[1].text, /no public sites right now$/);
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
  assert.ok(sent[0].text.length <= 3900 && sent[0].text.isWellFormed());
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
