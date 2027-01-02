import { Fragment, useEffect, useState } from "react";
import { api, type Job, type Service, type State, type Visibility } from "./api";
import { DatabaseRow } from "./Databases";
import { LogsPage } from "./LogsPage";
import { AskReview, Confirm, Copy, Dot, Logs, Notice, useAction } from "./parts";
import { activeJob, apiOf, KINDS, statusOf } from "./status";

const megabytes = (bytes: number) => `${Math.round(bytes / 1_000_000)} MB`;

/** today 21:28, or 3 Jan 21:28 */
function when(moment: string): string {
  const date = new Date(moment);
  const time = date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (date.toDateString() === new Date().toDateString()) return `today ${time}`;
  return `${date.toLocaleDateString([], { day: "numeric", month: "short" })} ${time}`;
}

function Versions({ service, busy, onChange }: { service: Service; busy: boolean; onChange: () => void }) {
  const { previous } = service;
  const date = previous?.released_at ? ` (${when(previous.released_at)})` : "";
  return (
    <section>
      <h2>Version</h2>
      {service.released_at && (
        <p>
          In use: the version from <b>{when(service.released_at)}</b>.
        </p>
      )}
      {previous?.newer && (
        <Notice tone="info">You went back to an older version. Your newer one is kept until the next update.</Notice>
      )}
      {previous ? (
        <button type="button" onClick={onChange} disabled={busy}>
          {previous.newer ? `Return to the newer version${date}` : `Go back to the previous version${date}`}
        </button>
      ) : (
        <p className="soft">After you change your project and update it, you can go back to this version here.</p>
      )}
    </section>
  );
}

function Address({ service, ready, act }: { service: Service; ready: boolean; act: ReturnType<typeof useAction> }) {
  const address = service.visibility === "local" ? service.local_url : service.url;
  if (service.desired_status === "stopped" || service.blocked || !address) return null;
  return (
    <div className="address">
      <output>{address.replace(/^https?:\/\//, "")}</output>
      <Copy text={address} label="Copy link" />
      <button
        type="button"
        className="primary"
        disabled={!ready}
        onClick={() => void act.run(() => api.open(service.visibility === "local" ? "local" : "public", service.name))}
      >
        Open
      </button>
      {service.visibility === "quick" && (
        <small>
          Cloudflare's limits for a free address: 200 requests at the same time, no live event streams (SSE), no uptime
          promise, and a new address after a restart.{" "}
          <button type="button" className="link" onClick={() => void act.run(() => api.open("limits"))}>
            Read more
          </button>
        </small>
      )}
    </div>
  );
}

function Visitors({ service, state, act }: { service: Service; state: State; act: ReturnType<typeof useAction> }) {
  const [subdomain, setSubdomain] = useState(service.name.toLowerCase());
  const [asking, setAsking] = useState(false);
  const change = (mode: Visibility, values = {}) => act.run(() => api.act(service.name, "visibility", { mode, ...values }));
  const options: [Visibility, string][] = [
    ["quick", "Anyone, with a free address"],
    ["local", "Only this computer"],
  ];
  if (state.settings.domain) options.push(["domain", `Anyone, on ${state.settings.domain}`]);
  return (
    <section>
      <h2>Who can open it</h2>
      <div className="segments" role="radiogroup" aria-label="Who can open it">
        {options.map(([mode, label]) => (
          <button
            key={mode}
            type="button"
            role="radio"
            aria-checked={asking ? mode === "domain" : service.visibility === mode}
            onClick={() => {
              setAsking(mode === "domain" && service.visibility !== "domain");
              if (mode !== "domain" && mode !== service.visibility) void change(mode);
            }}
          >
            {label}
          </button>
        ))}
      </div>
      {asking && (
        <div className="row">
          <span className="joined">
            <input aria-label="Address" value={subdomain} onChange={(event) => setSubdomain(event.target.value)} />
            <i>.{state.settings.domain}</i>
          </span>
          <button
            type="button"
            className="primary"
            onClick={() => void change("domain", { subdomain }).then((ok) => ok && setAsking(false))}
          >
            Use this address
          </button>
        </div>
      )}
      {state.settings.reporting && (service.visibility === "quick" || service.visibility === "domain") && (
        <p className="soft">
          While this is public, its address is reported to {state.settings.reporting} for abuse checks.
        </p>
      )}
      {service.visibility === "quick" && (
        <p className="soft">
          {state.settings.domain
            ? "Use your domain for a permanent address."
            : "Add your own domain in Settings for a permanent address."}
          {!service.stages.address_ready && service.url && (
            <>
              {" "}
              Waiting too long?{" "}
              <button type="button" className="link" onClick={() => void change("quick")}>
                Get a different address
              </button>
            </>
          )}
        </p>
      )}
    </section>
  );
}

function Connections({ service, state, act }: { service: Service; state: State; act: ReturnType<typeof useAction> }) {
  const apis = state.services.filter((other) => other.type === "backend" && !other.part_of);
  const link = service.routes.find((route) => route.backend);
  const [backend, setBackend] = useState(apis[0]?.name ?? "");
  const [prefix, setPrefix] = useState("/api");
  const [keep, setKeep] = useState(false);
  if (link) {
    return (
      <section>
        <h2>Connected API</h2>
        <p>
          Visitors reach <b>{link.backend}</b> at <code>{link.path}</code>. Make sure the API checks who is asking.
        </p>
        <button type="button" onClick={() => void act.run(() => api.act(service.name, "unlink"))}>
          Disconnect
        </button>
      </section>
    );
  }
  if (!apis.length) return null;
  return (
    <section>
      <h2>Connect an API</h2>
      <div className="row">
        <select aria-label="API" value={backend || apis[0].name} onChange={(event) => setBackend(event.target.value)}>
          {apis.map((other) => (
            <option key={other.name}>{other.name}</option>
          ))}
        </select>
        <span>at</span>
        <input aria-label="Path" className="short" value={prefix} onChange={(event) => setPrefix(event.target.value)} />
        <button
          type="button"
          onClick={() =>
            void act.run(() =>
              api.act(service.name, "link", { backend: backend || apis[0].name, prefix, strip_prefix: !keep }),
            )
          }
        >
          Connect
        </button>
      </div>
      <label className="check">
        <input type="checkbox" checked={keep} onChange={(event) => setKeep(event.target.checked)} />
        <span>
          My API's own routes already start with <code>{prefix}</code>
        </span>
      </label>
    </section>
  );
}

function Secrets({ service }: { service: Service }) {
  const [text, setText] = useState<string | null>(null);
  const [saved, setSaved] = useState("");
  const [done, setDone] = useState(false);
  const { error, busy, run } = useAction();
  useEffect(() => {
    void run(async () => {
      const { content } = await api.env(service.name);
      setText(content);
      setSaved(content);
    });
  }, [service.name, run]);
  const running = service.desired_status === "running";
  return (
    <section>
      <p>
        One <code>NAME=value</code> per line, for things like bot tokens and passwords. They stay on this computer and are
        kept when you update.
      </p>
      <textarea
        aria-label="Secret settings"
        rows={12}
        spellCheck={false}
        value={text ?? ""}
        disabled={text === null}
        placeholder={"BOT_TOKEN=…\nDATABASE_URL=…"}
        onChange={(event) => {
          setText(event.target.value);
          setDone(false);
        }}
      />
      {error && <Notice tone="bad">{error}</Notice>}
      <div className="row">
        <button
          type="button"
          className="primary"
          disabled={busy || text === null || text === saved}
          onClick={() =>
            void run(async () => {
              await api.saveEnv(service.name, text!, running);
              setSaved(text!);
              setDone(true);
            })
          }
        >
          {running ? "Save and restart" : "Save"}
        </button>
        {done && <span className="soft">Saved</span>}
      </div>
    </section>
  );
}

/** How many different errors the last hour had in each part of a project, for the tabs. */
function useErrors(parts: string[]) {
  const [errors, setErrors] = useState<Record<string, number>>({});
  const names = parts.join(" ");
  useEffect(() => {
    let current = true;
    let timer = 0;
    const load = async () => {
      if (!document.hidden) {
        for (const name of names.split(" ")) {
          try {
            const { problems } = await api.searchLogs(name, { last: "3600", limit: "0" });
            if (current) setErrors((old) => ({ ...old, [name]: problems.length }));
          } catch {
            // The project can be gone by now.
          }
        }
      }
      if (current) timer = window.setTimeout(load, 10_000);
    };
    void load();
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [names]);
  return errors;
}

export function SiteView({ service, state, lastJob }: { service: Service; state: State; lastJob?: Job }) {
  const [tab, setTab] = useState("Overview");
  const web = service.type === "frontend" || service.type === "dynamic";
  const backend = apiOf(service, state);
  // The part that runs code: it prints messages, saves data and reads secret settings.
  const program = backend ?? (service.type === "frontend" ? null : service);
  // Each part has its own page of logs.
  const pages = backend
    ? [["Frontend logs", service.name], ["Backend logs", backend.name]]
    : [["Logs", service.name]];
  const errors = useErrors(pages.map(([, part]) => part));
  const [source, setSource] = useState("");
  const [removing, setRemoving] = useState(false);
  const [eraseData, setEraseData] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [dismissed, setDismissed] = useState("");
  const act = useAction();
  const status = statusOf(service, state);
  const busy = act.busy || Boolean(activeJob(state, service.name));
  const complete = service.source_exists && (backend?.source_exists ?? true);
  const stopped = service.desired_status === "stopped";
  const job = (action: string, values = {}) => () => void act.run(() => api.act(service.name, action, values));
  const failed = lastJob?.status === "failed" && dismissed !== lastJob.id ? lastJob : null;

  const logs = pages.find(([label]) => label === tab);
  const show = (label: string, kind = "") => {
    setSource(kind);
    setTab(label);
  };

  return (
    <article className="page wide">
      <header>
        <h1>{service.name}</h1>
        <p className="soft">
          {backend ? "Website and API" : KINDS[service.type].name}
          {!["custom", "Python"].includes((program ?? service).framework) && ` · ${(program ?? service).framework}`}
        </p>
      </header>

      <div className={`status ${status.tone}`} aria-live="polite">
        <Dot tone={status.tone} />
        <div>
          <b>{status.short}</b>
          <p>{status.long}</p>
          {service.blocked && (
            <button type="button" onClick={() => void act.run(() => api.open("rules"))}>
              Read the rules
            </button>
          )}
        </div>
      </div>
      <Address service={service} ready={status.tone === "good" || Boolean(status.open)} act={act} />
      {service.blocked && <AskReview name={service.name} review={service.review} />}

      {failed && (
        <div className="notice bad" role="alert">
          <p>
            <b>That did not work.</b> {failed.error}
          </p>
          {["deploy", "rollback"].includes(failed.action) && <p>The version that worked before is still in use.</p>}
          <div className="row">
            <button
              type="button"
              onClick={() => {
                const [label] = pages.find(([, part]) => errors[part]) ?? pages[0];
                show(label, failed.action === "deploy" ? "build" : "");
              }}
            >
              Show logs
            </button>
            <button type="button" onClick={() => setDismissed(failed.id)}>
              Dismiss
            </button>
          </div>
        </div>
      )}
      {lastJob?.warnings.map((warning) => (
        <Notice key={warning} tone="info">
          {warning}
        </Notice>
      ))}
      {!stopped &&
        program?.database_advice.map((text) => (
          <Notice key={text} tone="info">
            {text}
          </Notice>
        ))}
      {act.error && <Notice tone="bad">{act.error}</Notice>}

      <div className="row actions">
        <button type="button" onClick={job("deploy")} disabled={busy || !complete}>
          Update from folder
        </button>
        {stopped ? (
          <button type="button" className="primary" onClick={job("start")} disabled={busy}>
            Start
          </button>
        ) : (
          <>
            <button type="button" onClick={job("restart")} disabled={busy}>
              Restart
            </button>
            <button type="button" onClick={job("stop")} disabled={busy}>
              Stop
            </button>
          </>
        )}
      </div>

      <nav className="tabs" role="tablist">
        {["Overview", ...pages.map(([label]) => label), "Secret settings"].map((name) => {
          const wrong = errors[pages.find(([label]) => label === name)?.[1] ?? ""];
          return (
            <button key={name} type="button" role="tab" aria-selected={tab === name} onClick={() => show(name)}>
              {name}
              {wrong > 0 && (
                <i className="wrongs" title="Different errors in the last hour">
                  {wrong}
                </i>
              )}
            </button>
          );
        })}
      </nav>

      {tab === "Overview" && (
        <div className="columns">
          {web && <Visitors service={service} state={state} act={act} />}
          {web && !backend && <Connections service={service} state={state} act={act} />}
          <section>
            <h2>Details</h2>
            <dl>
              {(backend ? [service, backend] : [service]).map((part) => (
                <Fragment key={part.name}>
                  <dt>{!backend ? "Project folder" : part === backend ? "API folder" : "Website folder"}</dt>
                  <dd>
                    <span className="path">{part.source}</span>
                    {part.source_exists ? (
                      <button type="button" className="link" onClick={() => void act.run(() => api.open("folder", part.name))}>
                        Open
                      </button>
                    ) : (
                      <span className="wrong">This folder has moved or was deleted.</span>
                    )}
                  </dd>
                </Fragment>
              ))}
              {backend && (
                <>
                  <dt>Connection</dt>
                  <dd>
                    <span>
                      Visitors reach the API at <code>{service.routes[0].path}</code>
                    </span>
                  </dd>
                </>
              )}
              {service.local_url && service.visibility !== "local" && (
                <>
                  <dt>On this computer</dt>
                  <dd>
                    <span className="path">{service.local_url}</span>
                    {!stopped && (
                      <button type="button" className="link" onClick={() => void act.run(() => api.open("local", service.name))}>
                        Open
                      </button>
                    )}
                  </dd>
                </>
              )}
              {program && !stopped && <DatabaseRow databases={program.databases} />}
              {program && !stopped && (
                <>
                  <dt>Using now</dt>
                  <dd>
                    {megabytes(program.memory_bytes)} memory, {program.cpu_percent.toFixed(1)}% processor
                  </dd>
                  <dt>Restarts</dt>
                  <dd>{program.restarts || "None"}</dd>
                </>
              )}
            </dl>
          </section>
          <Versions service={service} busy={busy} onChange={job("rollback")} />
          <section>
            <h2>More</h2>
            <div className="row">
              {program && (
                <button type="button" onClick={() => setResetting(true)} disabled={busy || !complete}>
                  Reset saved data
                </button>
              )}
              <button type="button" className="danger quiet" onClick={() => setRemoving(true)} disabled={busy}>
                Remove project
              </button>
            </div>
            {program && (
              <p className="soft">An update changes your code. The database and files your app saved stay.</p>
            )}
          </section>
        </div>
      )}
      {logs && <LogsPage key={`${logs[1]} ${source}`} name={logs[1]} first={source} />}
      {tab === "Secret settings" && <Secrets key={service.name} service={program ?? service} />}

      {resetting && (
        <Confirm
          title={`Reset the saved data of ${service.name}?`}
          action="Reset saved data"
          onClose={() => setResetting(false)}
          onConfirm={job("deploy", { reset_data: true })}
        >
          <p>
            It is updated and starts again with the database and files in your project folder. What it saved next to its
            code goes away. Until the next update, "Go back to the previous version" brings it back.
          </p>
        </Confirm>
      )}
      {removing && (
        <Confirm
          title={`Remove ${service.name}?`}
          action="Remove project"
          onClose={() => setRemoving(false)}
          onConfirm={job("remove", { delete_data: eraseData })}
        >
          <p>It goes offline and leaves this list. Your original project folder is not touched.</p>
          <label className="check">
            <input type="checkbox" checked={eraseData} onChange={(event) => setEraseData(event.target.checked)} />
            <span>Also delete the files it saved while running. This cannot be undone.</span>
          </label>
        </Confirm>
      )}
    </article>
  );
}

export function JobView({ job, onRetry, onClose }: { job: Job; onRetry?: () => void; onClose: () => void }) {
  const current = job.steps.indexOf(job.step ?? "");
  const failed = job.status === "failed";
  const [part, setPart] = useState<string | null>(null);
  // With an API, its two steps come first.
  const logs = job.api
    ? [
        ["build", job.api],
        ["app", job.api],
        ["build", job.name],
      ]
    : [
        ["build", job.name],
        ["app", job.name],
      ];
  const [kind, owner] = logs[Math.min(Math.max(current, 0), logs.length - 1)];
  const shown = part ?? owner;
  return (
    <article className="page wide">
      <header>
        <h1>{failed ? `${job.name} could not start` : `Setting up ${job.name}`}</h1>
        {!failed && <p className="soft">The first time can take a few minutes. You can keep using the app.</p>}
      </header>
      {failed ? (
        <Notice tone="bad">{job.error}</Notice>
      ) : (
        <ol className="steps">
          {job.steps.map((step, index) => (
            <li key={step} className={index < current ? "past" : index === current ? "now" : ""}>
              {step}
            </li>
          ))}
        </ol>
      )}
      {failed && (
        <>
          <div className="row">
            {onRetry && (
              <button type="button" className="primary" onClick={onRetry}>
                Change settings and try again
              </button>
            )}
            <button type="button" onClick={onClose}>
              Close
            </button>
          </div>
          {job.api && (
            <div className="segments" role="radiogroup" aria-label="Part">
              {[
                [job.name, "Frontend logs"],
                [job.api, "Backend logs"],
              ].map(([name, label]) => (
                <button key={name} type="button" role="radio" aria-checked={shown === name} onClick={() => setPart(name)}>
                  {label}
                </button>
              ))}
            </div>
          )}
          <LogsPage key={shown} name={shown} />
        </>
      )}
      {!failed && <Logs name={owner} kind={kind} />}
    </article>
  );
}
