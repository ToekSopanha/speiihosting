import { useEffect, useState } from "react";
import { api, type Job, type Service, type State, type Visibility } from "./api";
import { Confirm, Copy, Dot, Logs, Notice, useAction } from "./parts";
import { activeJob, KINDS, statusOf } from "./status";

const megabytes = (bytes: number) => `${Math.round(bytes / 1_000_000)} MB`;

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
          The free address changes when hosting restarts.{" "}
          {state.settings.domain ? "Use your domain for a permanent one." : "Add your own domain in Settings for a permanent one."}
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
  const apis = state.services.filter((other) => other.type === "backend");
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

const TABS = ["Overview", "Logs", "Secret settings"] as const;

export function SiteView({ service, state, lastJob }: { service: Service; state: State; lastJob?: Job }) {
  const [tab, setTab] = useState<(typeof TABS)[number]>("Overview");
  const web = service.type === "frontend" || service.type === "dynamic";
  const [log, setLog] = useState(service.type === "frontend" ? "visitors" : "app");
  const [removing, setRemoving] = useState(false);
  const [eraseData, setEraseData] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [dismissed, setDismissed] = useState("");
  const act = useAction();
  const status = statusOf(service, state);
  const busy = act.busy || Boolean(activeJob(state, service.name));
  const stopped = service.desired_status === "stopped";
  const job = (action: string, values = {}) => () => void act.run(() => api.act(service.name, action, values));
  const failed = lastJob?.status === "failed" && dismissed !== lastJob.id ? lastJob : null;

  const logKinds = [
    ...(service.type === "frontend" ? [] : [["app", "Messages"]]),
    ...(web ? [["visitors", "Visitors"]] : []),
    ["build", "Build"],
    ...(service.visibility === "quick" ? [["tunnel", "Connection"]] : []),
  ];

  return (
    <article className="page wide">
      <header>
        <h1>{service.name}</h1>
        <p className="soft">
          {KINDS[service.type].name}
          {!["custom", "Python"].includes(service.framework) && ` · ${service.framework}`}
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
      <Address service={service} ready={status.tone === "good"} act={act} />

      {failed && (
        <div className="notice bad" role="alert">
          <p>
            <b>That did not work.</b> {failed.error}
          </p>
          {failed.action === "deploy" && <p>The version that worked before is still in use.</p>}
          <div className="row">
            <button
              type="button"
              onClick={() => {
                setTab("Logs");
                setLog(failed.action === "deploy" ? "build" : "app");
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
      {act.error && <Notice tone="bad">{act.error}</Notice>}

      <div className="row actions">
        <button type="button" onClick={job("deploy")} disabled={busy || !service.source_exists}>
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
        {TABS.map((name) => (
          <button key={name} type="button" role="tab" aria-selected={tab === name} onClick={() => setTab(name)}>
            {name}
          </button>
        ))}
      </nav>

      {tab === "Overview" && (
        <>
          {web && <Visitors service={service} state={state} act={act} />}
          {web && <Connections service={service} state={state} act={act} />}
          <section>
            <h2>Details</h2>
            <dl>
              <dt>Project folder</dt>
              <dd>
                <span className="path">{service.source}</span>
                {service.source_exists ? (
                  <button type="button" className="link" onClick={() => void act.run(() => api.open("folder", service.name))}>
                    Open
                  </button>
                ) : (
                  <span className="wrong">This folder has moved or was deleted.</span>
                )}
              </dd>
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
              {service.type !== "frontend" && !stopped && (
                <>
                  <dt>Using now</dt>
                  <dd>
                    {megabytes(service.memory_bytes)} memory, {service.cpu_percent.toFixed(1)}% processor
                  </dd>
                  <dt>Restarts</dt>
                  <dd>{service.restarts || "None"}</dd>
                </>
              )}
            </dl>
          </section>
          <section>
            <h2>More</h2>
            <div className="row">
              <button type="button" onClick={job("rollback")} disabled={busy || !service.rollback_available}>
                Go back to the previous version
              </button>
              {service.type !== "frontend" && (
                <button type="button" onClick={() => setResetting(true)} disabled={busy || !service.source_exists}>
                  Reset saved data
                </button>
              )}
              <button type="button" className="danger quiet" onClick={() => setRemoving(true)} disabled={busy}>
                Remove project
              </button>
            </div>
            {service.type !== "frontend" && (
              <p className="soft">An update changes your code. The database and files your app saved stay.</p>
            )}
          </section>
        </>
      )}
      {tab === "Logs" && (
        <section>
          <div className="segments" role="radiogroup" aria-label="Log">
            {logKinds.map(([kind, label]) => (
              <button key={kind} type="button" role="radio" aria-checked={log === kind} onClick={() => setLog(kind)}>
                {label}
              </button>
            ))}
          </div>
          <Logs name={service.name} kind={log} />
        </section>
      )}
      {tab === "Secret settings" && <Secrets key={service.name} service={service} />}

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

const STEPS = ["Copying and preparing your project", "Starting it and checking that it answers"];

export function JobView({ job, onRetry, onClose }: { job: Job; onRetry?: () => void; onClose: () => void }) {
  const current = STEPS.indexOf(job.step ?? "");
  const failed = job.status === "failed";
  // Show the log of the step that is running, or that failed, until the user picks one.
  const [chosen, setLog] = useState<string | null>(null);
  const log = chosen ?? (current === 1 ? "app" : "build");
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
          {STEPS.map((step, index) => (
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
          <div className="segments" role="radiogroup" aria-label="Log">
            {[
              ["build", "Build"],
              ["app", "Messages"],
            ].map(([kind, label]) => (
              <button key={kind} type="button" role="radio" aria-checked={log === kind} onClick={() => setLog(kind)}>
                {label}
              </button>
            ))}
          </div>
        </>
      )}
      <Logs name={job.name} kind={log} />
    </article>
  );
}
