import { StrictMode, useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { ChooseFolder, draftFor, ReviewProject, type Draft } from "./AddSite";
import { api, type State } from "./api";
import { Banned } from "./Banned";
import { Dot, Notice, useAction } from "./parts";
import { Settings } from "./Settings";
import { JobView, SiteView } from "./SiteView";
import { projectsOf, statusOf } from "./status";
import { Welcome } from "./Welcome";
import "./styles.css";

type View = { page: "project"; name: string } | { page: "add" } | { page: "settings" };

function App() {
  const [state, setState] = useState<State | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [view, setView] = useState<View | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [closed, setClosed] = useState<string[]>([]);
  const hosting = useAction();
  const known = useRef<string[]>([]);

  const refresh = useCallback(async () => {
    try {
      setState(await api.state());
      setProblem(null);
    } catch (error) {
      setProblem((error as Error).message);
    }
  }, []);

  useEffect(() => {
    let live = true;
    let timer = 0;
    const loop = async () => {
      await refresh();
      if (live) timer = window.setTimeout(loop, document.hidden ? 5000 : 1000);
    };
    void loop();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [refresh]);

  if (!state) return <main className="loading">{problem ? <Notice tone="bad">{problem}</Notice> : "Loading…"}</main>;

  if (state.banned) return <Banned banned={state.banned} refresh={refresh} />;
  if (state.welcome) return <Welcome state={state} refresh={refresh} />;
  const projects = projectsOf(state);

  // New projects are listed while they are still being set up, or when that failed.
  const setups = state.jobs.filter(
    (job) =>
      job.action === "host" &&
      job.status !== "done" &&
      !closed.includes(job.id) &&
      !state.services.some((service) => service.name === job.name) &&
      !state.jobs.some((other) => other.name === job.name && other.started > job.started),
  );
  const names = [...projects.map((service) => service.name), ...setups.map((job) => job.name)];
  // After a removal, show another project instead of an empty page.
  const lost = view?.page === "project" && !names.includes(view.name);
  const settling = lost && !known.current.includes(view.name);
  known.current = names;
  const shown: View = view && (!lost || settling) ? view : names.length ? { page: "project", name: names[0] } : { page: "add" };

  const working = state.jobs.some((job) => job.status === "running");
  const selected = shown.page === "project" ? shown.name : null;
  const service = projects.find((item) => item.name === selected);
  const setup = setups.find((job) => job.name === selected);
  const lastJob = state.jobs.filter((job) => job.name === selected && job.action !== "host").at(-1);
  const hostJob = state.jobs.filter((job) => job.name === selected && job.action === "host").at(-1);

  return (
    <div className="app">
      <aside>
        <div className="brand">
          <img src="/icon.svg" alt="" width="32" height="32" />
          <b>SpeiiHosting</b>
        </div>
        <nav aria-label="Projects">
          {projects.map((item) => {
            const status = statusOf(item, state);
            return (
              <button
                key={item.name}
                type="button"
                className="item"
                aria-current={selected === item.name}
                onClick={() => setView({ page: "project", name: item.name })}
              >
                <Dot tone={status.tone} />
                <span>
                  <b>{item.name}</b>
                  <small>{status.short}</small>
                </span>
              </button>
            );
          })}
          {setups.map((job) => (
            <button
              key={job.id}
              type="button"
              className="item"
              aria-current={selected === job.name}
              onClick={() => setView({ page: "project", name: job.name })}
            >
              <Dot tone={job.status === "failed" ? "bad" : "busy"} />
              <span>
                <b>{job.name}</b>
                <small>{job.status === "failed" ? "Could not start" : "Setting up"}</small>
              </span>
            </button>
          ))}
          <button
            type="button"
            className="item add"
            aria-current={shown.page === "add"}
            onClick={() => {
              if (draft?.sent && state.services.some((item) => item.name === draft.name.trim())) setDraft(null);
              setView({ page: "add" });
            }}
          >
            <i aria-hidden="true">+</i> Add project
          </button>
        </nav>
        <footer>
          {hosting.error && <Notice tone="bad">{hosting.error}</Notice>}
          {state.update && (
            <button type="button" className="item update" onClick={() => void hosting.run(() => api.open("download"))}>
              <span>
                <b>Version {state.update} is ready</b>
                <small>Download</small>
              </span>
            </button>
          )}
          {state.services.length > 0 && (state.hosting || !working) && (
            <button
              type="button"
              className="item"
              disabled={hosting.busy}
              onClick={() => void hosting.run(async () => (await api.hosting(!state.hosting), refresh()))}
            >
              {hosting.busy ? "One moment…" : state.hosting ? "Pause all hosting" : "Resume hosting"}
            </button>
          )}
          <button
            type="button"
            className="item"
            aria-current={shown.page === "settings"}
            onClick={() => setView({ page: "settings" })}
          >
            Settings
          </button>
          <p>Projects stay online after you close this window.</p>
        </footer>
      </aside>
      <main>
        {problem && <Notice tone="bad">{problem}</Notice>}
        {shown.page === "settings" && <Settings state={state} refresh={refresh} />}
        {shown.page === "add" &&
          (draft ? (
            <ReviewProject
              state={state}
              draft={draft}
              onChange={setDraft}
              onCancel={() => setDraft(null)}
              onStarted={() => {
                setDraft({ ...draft, sent: true });
                void refresh();
                setView({ page: "project", name: draft.name.trim() });
              }}
            />
          ) : (
            <ChooseFolder state={state} refresh={refresh} first={!names.length} onProject={(project) => setDraft(draftFor(project))} />
          ))}
        {service && (
          <SiteView key={service.name} service={service} state={state} lastJob={lastJob ?? hostJob} />
        )}
        {!service && setup && (
          <JobView
            key={setup.id}
            job={setup}
            onRetry={draft?.name.trim() === setup.name ? () => setView({ page: "add" }) : undefined}
            onClose={() => {
              setClosed((ids) => [...ids, setup.id]);
              if (draft?.name.trim() === setup.name) setDraft(null);
              setView(null);
            }}
          />
        )}
        {shown.page === "project" && !service && !setup && <p className="loading">Starting…</p>}
      </main>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
