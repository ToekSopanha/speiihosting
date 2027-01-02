import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { api, type Review } from "./api";
import type { Tone } from "./status";

export const Dot = ({ tone }: { tone: Tone }) => <span className={`dot ${tone}`} aria-hidden="true" />;

export function Notice({ tone, children }: { tone: "bad" | "info"; children: ReactNode }) {
  return (
    <p className={`notice ${tone}`} role={tone === "bad" ? "alert" : "status"}>
      {children}
    </p>
  );
}

/** Run something that can fail, showing the reason beside the button that started it. */
export function useAction() {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const run = useCallback(async (work: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await work();
      return true;
    } catch (reason) {
      setError((reason as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }, []);
  return { error, busy, run, setError };
}

export function Copy({ text, label = "Copy" }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      return; // The address stays selectable.
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 1600);
  };
  return (
    <button type="button" onClick={copy} disabled={!text}>
      {copied ? "Copied" : label}
    </button>
  );
}

const EMPTY: Record<string, string> = {
  app: "Nothing yet. Messages your project prints will appear here.",
  build: "No build has run yet.",
  tunnel: "No connection messages yet.",
  visitors: "No visitors yet.",
};

export function Logs({ name, kind }: { name: string; kind: string }) {
  const [text, setText] = useState<string | null>(null);
  const box = useRef<HTMLPreElement>(null);
  const pinned = useRef(true);

  useEffect(() => {
    let live = true;
    let timer = 0;
    setText(null);
    pinned.current = true;
    const load = async () => {
      try {
        const next = (await api.logs(name, kind)).text;
        if (live) setText(next);
      } catch {
        if (live) setText((old) => old ?? "");
      }
      if (live) timer = window.setTimeout(load, 1000);
    };
    void load();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [name, kind]);

  // Follow new lines, unless the reader has scrolled up.
  useEffect(() => {
    if (pinned.current && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [text]);

  return (
    <div className="log">
      <pre
        ref={box}
        tabIndex={0}
        onScroll={(event) => {
          const view = event.currentTarget;
          pinned.current = view.scrollHeight - view.scrollTop - view.clientHeight < 24;
        }}
      >
        {text === null ? "Loading…" : text || EMPTY[kind]}
      </pre>
      <Copy text={text ?? ""} label="Copy all" />
    </div>
  );
}

export function Confirm(props: {
  title: string;
  action: string;
  children: ReactNode;
  onConfirm: () => void;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => dialog.current?.showModal(), []);
  return (
    <dialog ref={dialog} onClose={props.onClose} aria-labelledby="confirm-title">
      <h2 id="confirm-title">{props.title}</h2>
      {props.children}
      <div className="row end">
        <button type="button" onClick={() => dialog.current?.close()}>
          Cancel
        </button>
        <button
          type="button"
          className="danger"
          onClick={() => {
            props.onConfirm();
            dialog.current?.close();
          }}
        >
          {props.action}
        </button>
      </div>
    </dialog>
  );
}

/** Ask the developer to look again at a blocked project, or at the whole computer without a name. */
export function AskReview({ name, review, refresh }: { name?: string; review: Review; refresh?: () => Promise<void> }) {
  const [text, setText] = useState("");
  const { error, busy, run } = useAction();
  if (review === "open") return <p className="soft">Your message was sent. The answer comes here.</p>;
  return (
    <form
      className="review"
      onSubmit={(event) => {
        event.preventDefault();
        void run(async () => (await api.review(text, name), refresh?.()));
      }}
    >
      {review === "kept" ? (
        <p>
          The developer looked at it again, and it stays blocked.{" "}
          <button type="button" className="link" onClick={() => void run(() => api.open("help"))}>
            Write on GitHub
          </button>
        </p>
      ) : (
        <>
          <label htmlFor="review">
            <b>Is this a mistake?</b>
            <small>Say what your project is for. Do not write passwords here.</small>
          </label>
          <textarea id="review" rows={3} maxLength={500} value={text} onChange={(event) => setText(event.target.value)} />
          <button disabled={busy || !text.trim()}>{busy ? "Sending…" : "Ask for a review"}</button>
        </>
      )}
      {error && <Notice tone="bad">{error}</Notice>}
    </form>
  );
}

/** One line about what this copy tells its developer. RULES.md has the full list: keep both true. */
export function Told() {
  return (
    <p className="soft">
      To stop illegal sites, the developer sees your IP address, approximate location, computer model and ID, and the
      sites and bots you put online, and can ban a computer.{" "}
      <button type="button" className="link" onClick={() => void api.open("told")}>
        Read more
      </button>
    </p>
  );
}
