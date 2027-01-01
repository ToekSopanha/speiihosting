import { useState } from "react";
import { api, pickFolder, type State } from "./api";
import { Notice, useAction } from "./parts";

/** Shows where projects are kept. It can be changed until the first project is added. */
export function DataFolder({ state, refresh }: { state: State; refresh: () => Promise<void> }) {
  const [typing, setTyping] = useState(false);
  const [path, setPath] = useState("");
  const [chosen, setChosen] = useState<{ picked: string; folder: string } | null>(null);
  const { error, busy, run } = useAction();
  const check = async (picked: string) => {
    setChosen({ picked, folder: (await api.dataFolder(picked)).folder });
    setTyping(false);
  };
  const change = () =>
    run(async () => {
      if (!pickFolder) return setTyping(true);
      const picked = await pickFolder();
      if (picked) await check(picked);
    });

  return (
    <div className="place">
      {state.data_folder_problem && <Notice tone="bad">{state.data_folder_problem}</Notice>}
      <p className="soft">
        Hosted copies and saved data are kept in <span className="path">{state.data_folder}</span>.{" "}
        {state.data_folder_open ? (
          <button type="button" className="link" disabled={busy} onClick={() => void change()}>
            Change
          </button>
        ) : (
          "You can change it while you have no projects."
        )}
      </p>
      {typing && (
        <form
          className="row grow"
          onSubmit={(event) => {
            event.preventDefault();
            void run(() => check(path));
          }}
        >
          <input
            aria-label="New data folder"
            placeholder="Paste the full path of a folder"
            value={path}
            onChange={(event) => setPath(event.target.value)}
          />
          <button disabled={busy || !path.trim()}>Continue</button>
        </form>
      )}
      {chosen && (
        <div className="notice info">
          <p>
            Keep everything in <span className="path">{chosen.folder}</span>?
          </p>
          <div className="row">
            <button
              type="button"
              className="primary"
              disabled={busy}
              onClick={() =>
                void run(async () => {
                  await api.dataFolder(chosen.picked, true);
                  setChosen(null);
                  await refresh();
                })
              }
            >
              {busy ? "One moment…" : "Use this folder"}
            </button>
            <button type="button" disabled={busy} onClick={() => setChosen(null)}>
              Cancel
            </button>
          </div>
        </div>
      )}
      {error && <Notice tone="bad">{error}</Notice>}
    </div>
  );
}
