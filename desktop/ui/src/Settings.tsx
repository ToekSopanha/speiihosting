import { useState } from "react";
import { api, type State } from "./api";
import { Copy, Notice, useAction } from "./parts";

function Toggle(props: { title: string; hint: string; value: boolean; onChange: (value: boolean) => Promise<unknown> }) {
  const { error, busy, run } = useAction();
  return (
    <div className="setting">
      <label className="switch">
        <span>
          <b>{props.title}</b>
          <small>{props.hint}</small>
        </span>
        <input
          type="checkbox"
          role="switch"
          checked={props.value}
          disabled={busy}
          onChange={(event) => {
            const next = event.target.checked;
            void run(() => props.onChange(next));
          }}
        />
      </label>
      {error && <Notice tone="bad">{error}</Notice>}
    </div>
  );
}

function Domain({ state, refresh }: { state: State; refresh: () => Promise<void> }) {
  const [token, setToken] = useState("");
  const [domains, setDomains] = useState<string[] | null>(null);
  const [editing, setEditing] = useState(false);
  const { error, busy, run } = useAction();
  if (state.settings.domain && !editing) {
    return (
      <section>
        <h2>Your own domain</h2>
        <p>
          <b>{state.settings.domain}</b> is connected. You can choose it for each project.
        </p>
        <button type="button" onClick={() => setEditing(true)}>
          Use another domain
        </button>
      </section>
    );
  }
  return (
    <section>
      <h2>Your own domain (optional)</h2>
      <p>For a permanent address you need a domain that is already added to a free Cloudflare account.</p>
      <ol className="plain">
        <li>
          <button type="button" className="link" onClick={() => void run(() => api.open("token"))}>
            Open the Cloudflare token page
          </button>{" "}
          and create a custom token.
        </li>
        <li>
          Allow: Account – Cloudflare Tunnel – Edit, Zone – Zone – Read, Zone – DNS – Edit, and Zone – Cache Purge – Purge.
        </li>
        <li>Paste the token here. It is saved only on this computer.</li>
      </ol>
      <form
        className="row"
        onSubmit={(event) => {
          event.preventDefault();
          void run(async () => setDomains((await api.zones(token)).domains));
        }}
      >
        <input
          type="password"
          aria-label="Cloudflare API token"
          placeholder="Cloudflare API token"
          autoComplete="off"
          value={token}
          onChange={(event) => {
            setToken(event.target.value);
            setDomains(null);
          }}
        />
        <button className="primary" disabled={busy || !token.trim()}>
          Find my domains
        </button>
      </form>
      {domains?.length === 0 && <Notice tone="info">This token cannot see any domain. Check its permissions.</Notice>}
      {domains && domains.length > 0 && (
        <div className="row">
          {domains.map((domain) => (
            <button
              key={domain}
              type="button"
              disabled={busy}
              onClick={() =>
                void run(async () => {
                  await api.connect(token, domain);
                  setToken("");
                  setDomains(null);
                  setEditing(false);
                  await refresh();
                })
              }
            >
              Use {domain}
            </button>
          ))}
        </div>
      )}
      {error && <Notice tone="bad">{error}</Notice>}
    </section>
  );
}

export function Settings({ state, refresh }: { state: State; refresh: () => Promise<void> }) {
  const [limit, setLimit] = useState(String(state.settings.max_upload_mb));
  const { error, busy, run } = useAction();
  const save = async (values: object) => {
    await api.settings(values);
    await refresh();
  };
  return (
    <article className="page">
      <header>
        <h1>Settings</h1>
      </header>
      <section>
        <Toggle
          title="Start with this computer"
          hint="Your projects come back after you sign in."
          value={state.settings.autostart}
          onChange={(autostart) => save({ autostart })}
        />
        <Toggle
          title="Keep this computer awake"
          hint="Your projects go offline while the computer sleeps."
          value={state.settings.sleep_prevent}
          onChange={(sleep_prevent) => save({ sleep_prevent })}
        />
        <form
          className="setting row"
          onSubmit={(event) => {
            event.preventDefault();
            void run(() => save({ max_upload_mb: Number(limit) }));
          }}
        >
          <label htmlFor="limit">
            <b>Largest upload</b>
            <small>Cloudflare's free plan stops at 100 MB.</small>
          </label>
          <span className="joined">
            <input id="limit" className="short" type="number" min={1} max={102400} value={limit} onChange={(event) => setLimit(event.target.value)} />
            <i>MB</i>
          </span>
          <button disabled={busy || Number(limit) === state.settings.max_upload_mb}>Save</button>
        </form>
        {error && <Notice tone="bad">{error}</Notice>}
      </section>
      <Domain state={state} refresh={refresh} />
      {state.settings.reporting && (
        <section>
          <h2>Usage reports</h2>
          <p>
            This copy tells <b>{state.settings.reporting}</b> about the sites you put online, so its developer can check
            for abuse. A report has each public site's name, type, address, API path, status and start date, with the app
            version, your system version and a random ID for this computer.
          </p>
          <p className="soft">
            Sites set to "Only this computer" are never reported. Reports do not contain your files, secret settings or
            IP address.
          </p>
        </section>
      )}
      <section>
        <h2>This computer</h2>
        <dl>
          <dt>Node.js</dt>
          <dd>{state.tools.node ? "Installed" : "Not installed. Needed for React, Next.js and other JavaScript projects."}</dd>
          <dt>Web server</dt>
          <dd>{state.tools.nginx ? "Ready" : "Missing. Reinstall SpeiiHosting."}</dd>
          <dt>Cloudflare connector</dt>
          <dd>{state.tools.cloudflared ? "Ready" : "Missing. Reinstall SpeiiHosting."}</dd>
          <dt>Data folder</dt>
          <dd>
            <span className="path">{state.data_folder}</span>
            <Copy text={state.data_folder} />
          </dd>
          <dt>Version</dt>
          <dd>{state.version}</dd>
        </dl>
      </section>
    </article>
  );
}
