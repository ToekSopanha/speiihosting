import { api, type State } from "./api";
import { DataFolder } from "./DataFolder";
import { Notice, Told, useAction } from "./parts";

/** Shown once, and again when a new version sends more. Nothing new is sent before Continue. */
export function Welcome({ state, refresh }: { state: State; refresh: () => Promise<void> }) {
  const { error, busy, run } = useAction();
  return (
    <main className="welcome">
      <article className="page">
        <header>
          <img src="/icon.svg" alt="" width="72" height="72" />
          <h1>{state.returning ? "SpeiiHosting was updated" : "Welcome to SpeiiHosting"}</h1>
          <p className="soft">
            {state.returning
              ? "Please read the line below. Your projects stay as they are."
              : "Put your website, app or bot online from this computer, for free."}
          </p>
        </header>
        {error && <Notice tone="bad">{error}</Notice>}
        <div className="row">
          <button
            type="button"
            className="primary big"
            disabled={busy}
            onClick={() => void run(async () => (await api.welcome(), refresh()))}
          >
            Continue
          </button>
        </div>
        {!state.returning && <DataFolder state={state} refresh={refresh} />}
        <Told />
      </article>
    </main>
  );
}
