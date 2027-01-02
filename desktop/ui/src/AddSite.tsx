import { useEffect, useState } from "react";
import { api, pickFolder, type Kind, type Project, type State, type Visibility } from "./api";
import { DatabaseCheck } from "./Databases";
import { DataFolder } from "./DataFolder";
import { PairOptions, PairSummary } from "./PairReview";
import { Notice, useAction } from "./parts";
import { KINDS } from "./status";

export interface Draft {
  project: Project;
  name: string;
  type: Kind | null;
  visibility: Visibility;
  subdomain: string;
  run: string;
  build: string;
  directory: string;
  env: string;
  /** Host the website and the API that were found in this folder as one project. */
  together: boolean;
  apiRun: string;
  keepPrefix: boolean;
  /** Sent to the core. Kept so a failed setup can be corrected and tried again. */
  sent: boolean;
}

export function draftFor(project: Project): Draft {
  const { pair } = project;
  return {
    project,
    name: pair?.name ?? project.name,
    type: project.type,
    visibility: "quick",
    subdomain: (pair?.name ?? project.name).toLowerCase().replace(/[^a-z0-9-]+/g, "-"),
    run: "",
    build: "",
    directory: "",
    env: "",
    together: Boolean(pair),
    apiRun: "",
    keepPrefix: pair?.keep_prefix ?? false,
    sent: false,
  };
}

export function ChooseFolder(props: {
  state: State;
  refresh: () => Promise<void>;
  first: boolean;
  onProject: (project: Project) => void;
}) {
  const { first, onProject } = props;
  const [path, setPath] = useState("");
  const [typing, setTyping] = useState(!pickFolder);
  const { error, busy, run } = useAction();
  const load = async (folder: string) => onProject(await api.inspect(folder));
  const inspect = (folder: string) => run(() => load(folder));

  useEffect(() => {
    window.speiiDropped = (folder) => void inspect(folder);
    return () => {
      delete window.speiiDropped;
    };
  });

  return (
    <section className="page start">
      <svg viewBox="0 0 240 132" className="scene" aria-hidden="true">
        <path className="wave" d="M126 92c22 0 20-52 46-52" />
        <rect className="card" x="18" y="44" width="108" height="76" rx="12" />
        <rect className="fill" x="34" y="62" width="76" height="12" rx="6" />
        <rect className="line" x="34" y="84" width="76" height="7" rx="3.5" />
        <rect className="line" x="34" y="98" width="48" height="7" rx="3.5" />
        <circle className="globe" cx="196" cy="40" r="28" />
        <path className="mesh" d="M168 40h56M196 12c-18 16-18 40 0 56c18-16 18-40 0-56" />
      </svg>
      <h1>{first ? "Put your first project online" : "Add a project"}</h1>
      <p className="lead">
        Choose the folder that holds your website, app or bot. It runs on this computer and gets a free web address. A
        folder with a frontend and a backend inside works too.
      </p>
      {!typing ? (
        <>
          <button
            type="button"
            className="primary big"
            disabled={busy}
            onClick={() =>
              void run(async () => {
                const folder = await pickFolder!();
                if (folder) await load(folder);
              })
            }
          >
            {busy ? "One moment…" : "Choose folder"}
          </button>
          <p className="soft">
            You can also drag the folder onto this window, or{" "}
            <button type="button" className="link" onClick={() => setTyping(true)}>
              type its path
            </button>
            .
          </p>
        </>
      ) : (
        <form
          className="row grow"
          onSubmit={(event) => {
            event.preventDefault();
            void inspect(path);
          }}
        >
          <input
            aria-label="Project folder"
            placeholder="Paste the full path of your project folder"
            value={path}
            onChange={(event) => setPath(event.target.value)}
          />
          <button className="primary" disabled={busy || !path.trim()}>
            Continue
          </button>
        </form>
      )}
      {error && <Notice tone="bad">{error}</Notice>}
      {first && <DataFolder state={props.state} refresh={props.refresh} />}
    </section>
  );
}

export function ReviewProject(props: {
  state: State;
  draft: Draft;
  onChange: (draft: Draft) => void;
  onStarted: () => void;
  onCancel: () => void;
}) {
  const { draft, state } = props;
  const { project } = draft;
  const { error, busy, run } = useAction();
  const set = (values: Partial<Draft>) => props.onChange({ ...draft, ...values });
  const pair = draft.together ? project.pair : null;
  const web = Boolean(pair) || draft.type === "frontend" || draft.type === "dynamic";
  const needs = pair ? [...pair.website.needs, ...pair.api.needs] : project.needs;
  const needsNode = needs.includes("node");
  const name = draft.name.trim();
  const taken = state.services.some((service) => service.name === name || (pair && service.name === `${name}-api`));
  const valid = /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}$/.test(name);

  const submit = () =>
    run(async () => {
      await api.host({
        path: project.path,
        name,
        type: pair ? undefined : draft.type,
        api: pair ? { run: draft.apiRun.trim() } : undefined,
        keep_prefix: pair ? draft.keepPrefix : undefined,
        visibility: web ? draft.visibility : undefined,
        subdomain: draft.visibility === "domain" ? draft.subdomain : undefined,
        run: draft.run.trim(),
        build: draft.build.trim(),
        directory: draft.directory.trim(),
        env: draft.env,
      });
      props.onStarted();
    });

  const choices: [Visibility, string, string][] = [
    ["quick", "Anyone, with a free address", "Cloudflare picks the name. It changes when hosting restarts, so it is best for sharing and testing."],
    ["local", "Only this computer", "Try it privately first. You can put it online later."],
  ];
  if (state.settings.domain) {
    choices.push(["domain", `Anyone, on ${state.settings.domain}`, "A permanent address on your own domain."]);
  }

  return (
    <form
      className="page"
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <header>
        <h1>Check and put online</h1>
        <p className="path">{project.path}</p>
      </header>

      {needsNode && (
        <Notice tone="bad">
          This project needs Node.js, which is not installed on this computer. Install it, then close and open
          SpeiiHosting again.{" "}
          <button type="button" className="link" onClick={() => void run(() => api.open("node"))}>
            Get Node.js
          </button>
        </Notice>
      )}
      {needs.includes("php") && <Notice tone="bad">This project needs PHP, which is not installed.</Notice>}
      {!pair && project.message && !draft.run && <Notice tone="info">{project.message}</Notice>}

      <label className="field">
        <span>Name</span>
        <input value={draft.name} onChange={(event) => set({ name: event.target.value })} spellCheck={false} />
        {taken && <small className="wrong">You already have a project with this name.</small>}
        {!valid && <small className="wrong">Use letters, numbers, - and _ without spaces.</small>}
      </label>

      {pair && (
        <PairSummary
          pair={pair}
          busy={busy}
          onPart={(path) => void run(async () => props.onChange(draftFor(await api.inspect(path))))}
          onWhole={project.type ? () => set({ together: false }) : undefined}
        />
      )}

      {!pair && (
        <fieldset>
          <legend>What is it?</legend>
          <div className="choices two">
            {(Object.keys(KINDS) as Kind[]).map((kind) => (
              <label key={kind} className="choice">
                <input type="radio" name="kind" checked={draft.type === kind} onChange={() => set({ type: kind })} />
                <b>
                  {KINDS[kind].name}
                  {project.type === kind && (
                    <em>{project.framework && project.framework !== "custom" ? project.framework : "Looks right"}</em>
                  )}
                </b>
                <span>{KINDS[kind].hint}</span>
              </label>
            ))}
          </div>
        </fieldset>
      )}

      {(pair || (draft.type && draft.type !== "frontend")) && (
        <DatabaseCheck
          {...(pair?.api ?? project)}
          busy={busy}
          onCheck={() => void run(async () => set({ project: await api.inspect(project.path) }))}
        />
      )}

      {web && (
        <fieldset>
          <legend>Who can open it?</legend>
          <div className="choices">
            {choices.map(([value, title, hint]) => (
              <label key={value} className="choice">
                <input
                  type="radio"
                  name="visibility"
                  checked={draft.visibility === value}
                  onChange={() => set({ visibility: value })}
                />
                <b>{title}</b>
                <span>{hint}</span>
              </label>
            ))}
          </div>
          {draft.visibility === "domain" && (
            <label className="field">
              <span>Address</span>
              <span className="joined">
                <input value={draft.subdomain} onChange={(event) => set({ subdomain: event.target.value })} />
                <i>.{state.settings.domain}</i>
              </span>
            </label>
          )}
          {state.settings.reporting && draft.visibility !== "local" && (
            <p className="soft">
              Public sites are reported to {state.settings.reporting} for abuse checks. "Only this computer" is not.
            </p>
          )}
        </fieldset>
      )}

      <details>
        <summary>More options</summary>
        {pair && <PairOptions pair={pair} draft={draft} set={set} />}
        {!pair && draft.type !== "frontend" && (
          <label className="field">
            <span>Start command</span>
            <input
              value={draft.run}
              onChange={(event) => set({ run: event.target.value })}
              placeholder="Found automatically"
              spellCheck={false}
            />
          </label>
        )}
        <label className="field">
          <span>{pair ? "Build command of the website" : "Build command"}</span>
          <input
            value={draft.build}
            onChange={(event) => set({ build: event.target.value })}
            placeholder={(pair?.website ?? project).build ? "npm run build" : "None"}
            spellCheck={false}
          />
        </label>
        {(pair ? pair.website.type === "frontend" : draft.type === "frontend") && (
          <label className="field">
            <span>Folder with the finished pages</span>
            <input
              value={draft.directory}
              onChange={(event) => set({ directory: event.target.value })}
              placeholder="Found automatically, for example dist"
              spellCheck={false}
            />
          </label>
        )}
        <label className="field">
          <span>{pair ? "Secret settings of the API (.env)" : "Secret settings (.env)"}</span>
          <textarea
            rows={4}
            value={draft.env}
            onChange={(event) => set({ env: event.target.value })}
            placeholder={"BOT_TOKEN=…\nDATABASE_URL=…"}
            spellCheck={false}
          />
          <small>
            {(pair?.api ?? project).has_env
              ? "Your project's own .env file is used too. Values here win."
              : "One NAME=value per line. They stay on this computer."}
          </small>
        </label>
      </details>

      {(draft.type === "bot" || (web && draft.visibility !== "local")) && (
        <p className="soft">
          Fake login pages, scams, viruses, stolen content and other illegal projects are not allowed and will be turned off.{" "}
          <button type="button" className="link" onClick={() => void api.open("rules")}>
            Read the rules
          </button>
        </p>
      )}
      {error && <Notice tone="bad">{error}</Notice>}
      <div className="row bar">
        <button className="primary" disabled={busy || !(pair || draft.type) || !valid || taken || needsNode}>
          {web && draft.visibility !== "local" ? "Put online" : "Start"}
        </button>
        <button type="button" onClick={props.onCancel}>
          Choose another folder
        </button>
      </div>
    </form>
  );
}
