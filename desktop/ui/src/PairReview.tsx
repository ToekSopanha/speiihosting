import type { Draft } from "./AddSite";
import type { Pair, Part } from "./api";

const named = (part: Part) => (part.framework && part.framework !== "custom" ? `${part.folder} (${part.framework})` : part.folder);

/** What was found in a folder with a website and an API, and how to host only one of them. */
export function PairSummary(props: { pair: Pair; busy: boolean; onPart: (path: string) => void; onWhole?: () => void }) {
  const { pair } = props;
  return (
    <section>
      <h2>A website and its API, as one project</h2>
      <dl>
        <dt>Website</dt>
        <dd>{named(pair.website)}</dd>
        <dt>API</dt>
        <dd>{named(pair.api)}</dd>
        <dt>Connection</dt>
        <dd>
          <span>
            Your website reaches the API at <code>{pair.prefix}</code>
          </span>
        </dd>
      </dl>
      <p className="soft">
        Want only one of them? Host{" "}
        <button type="button" className="link" disabled={props.busy} onClick={() => props.onPart(pair.website.path)}>
          only the website
        </button>{" "}
        or{" "}
        <button type="button" className="link" disabled={props.busy} onClick={() => props.onPart(pair.api.path)}>
          only the API
        </button>
        {props.onWhole && (
          <>
            , or{" "}
            <button type="button" className="link" disabled={props.busy} onClick={props.onWhole}>
              the whole folder as one app
            </button>
          </>
        )}
        .
      </p>
    </section>
  );
}

export function PairOptions({ pair, draft, set }: { pair: Pair; draft: Draft; set: (values: Partial<Draft>) => void }) {
  return (
    <>
      <label className="field">
        <span>Start command of the API</span>
        <input
          value={draft.apiRun}
          onChange={(event) => set({ apiRun: event.target.value })}
          placeholder="Found automatically"
          spellCheck={false}
        />
      </label>
      <label className="check">
        <input
          type="checkbox"
          checked={draft.keepPrefix}
          onChange={(event) => set({ keepPrefix: event.target.checked })}
        />
        <span>
          My API's own routes already start with <code>{pair.prefix}</code>
        </span>
      </label>
    </>
  );
}
