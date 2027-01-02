import { api, type State } from "./api";
import { AskReview, Notice, useAction } from "./parts";

/** All that the app shows on a computer that the developer banned. */
export function Banned({ banned, refresh }: { banned: NonNullable<State["banned"]>; refresh: () => Promise<void> }) {
  const { error, run } = useAction();
  return (
    <main className="welcome">
      <article className="page">
        <header>
          <img src="/icon.svg" alt="" width="72" height="72" />
          <h1>This computer is banned</h1>
          <p className="soft">
            SpeiiHosting's developer stopped the app here for breaking the rules. Your projects are offline. Your files
            are safe.
          </p>
        </header>
        {banned.why && (
          <p>
            <b>Reason:</b> {banned.why}
          </p>
        )}
        {error && <Notice tone="bad">{error}</Notice>}
        <div className="row">
          <button type="button" onClick={() => void run(() => api.open("data"))}>
            Open my files
          </button>
          <button type="button" onClick={() => void run(() => api.open("rules"))}>
            Read the rules
          </button>
        </div>
        <AskReview review={banned.review} refresh={refresh} />
      </article>
    </main>
  );
}
