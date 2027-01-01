import { memo, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { api, type Level, type LogEntry, type LogResult, type Problem } from "./api";
import { Copy, Notice, useAction } from "./parts";

const RANGES = [
  ["900", "Last 15 minutes"],
  ["3600", "Last hour"],
  ["21600", "Last 6 hours"],
  ["86400", "Last 24 hours"],
  ["604800", "Last 7 days"],
  ["all", "All time"],
  ["custom", "Choose dates"],
] as const;

const LEVELS: [Level, string, string][] = [
  ["error", "Errors", "error"],
  ["warning", "Warnings", "warning"],
  ["info", "Info", "other"],
];

const SOURCES: Record<string, string> = {
  app: "Messages",
  requests: "Requests",
  browser: "Browser errors",
  visitors: "Visitors",
  build: "Build",
  tunnel: "Connection",
};
// The same, for one entry.
const SOURCE: Record<string, string> = {
  app: "Message",
  requests: "Request",
  browser: "Browser",
  visitors: "Visitor",
  build: "Build",
  tunnel: "Connection",
};

const PAGE = 300;

const clock = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit", second: "2-digit" });
const short = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
const day = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });

const today = (seconds: number) => new Date(seconds * 1000).toDateString() === new Date().toDateString();

function when(seconds: number | null, style = clock) {
  if (seconds === null) return "no time";
  const date = new Date(seconds * 1000);
  return today(seconds) ? style.format(date) : `${day.format(date)}, ${style.format(date)}`;
}

/** What a date and time field holds, in this computer's time. */
function field(seconds: number) {
  const date = new Date(seconds * 1000);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 19);
}

const many = (count: number, word: string) => `${count.toLocaleString()} ${word}${count === 1 ? "" : "s"}`;

/** Entries over time. Drag over a part of it, or click a bar, to see only that time. */
function Volume({ found, onPick }: { found: LogResult; onPick: (from: number, to: number) => void }) {
  const [active, setActive] = useState<number | null>(null);
  const [anchor, setAnchor] = useState<number | null>(null);
  const plot = useRef<HTMLDivElement>(null);
  const { bars, step } = found;
  const most = Math.max(1, ...bars.map((bar) => bar[0] + bar[1] + bar[2]));
  const start = (index: number) => found.from + index * step;
  const style = step < 60 ? clock : short;
  const label = (index: number) =>
    step >= 86_400 ? day.format(new Date(start(index) * 1000)) : when(start(index), style);
  const pick = (a: number, b: number) => {
    setAnchor(null);
    setActive(null);
    onPick(start(Math.min(a, b)), start(Math.max(a, b) + 1));
  };
  const at = (x: number) => {
    const box = plot.current!.getBoundingClientRect();
    return Math.min(bars.length - 1, Math.max(0, Math.floor(((x - box.left) / box.width) * bars.length)));
  };
  const keys = (event: KeyboardEvent) => {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (move) {
      event.preventDefault();
      setActive((old) => Math.min(bars.length - 1, Math.max(0, (old ?? (move > 0 ? -1 : bars.length)) + move)));
    } else if (event.key === "Enter" && active !== null) pick(active, active);
  };
  const bar = active === null ? null : bars[active];
  const chosen = (index: number) =>
    anchor !== null && active !== null && index >= Math.min(anchor, active) && index <= Math.max(anchor, active);

  return (
    <figure className="volume">
      <div
        ref={plot}
        className="plot"
        role="group"
        tabIndex={0}
        aria-label="Entries over time. Use the left and right arrow keys, and Enter to see one part."
        onKeyDown={keys}
        onBlur={() => setActive(null)}
        onPointerDown={(event) => {
          event.currentTarget.setPointerCapture(event.pointerId);
          setAnchor(at(event.clientX));
        }}
        onPointerMove={(event) => setActive(at(event.clientX))}
        onPointerUp={(event) => anchor !== null && pick(anchor, at(event.clientX))}
        onPointerCancel={() => setAnchor(null)}
        onPointerLeave={() => anchor === null && setActive(null)}
      >
        {bars.map((counts, index) => (
          <span key={index} className={chosen(index) ? "slot chosen" : index === active ? "slot active" : "slot"}>
            {LEVELS.map(([level], place) =>
              counts[place] ? (
                <i key={level} className={level} style={{ flexBasis: `${(counts[place] / most) * 100}%` }} />
              ) : null,
            )}
          </span>
        ))}
        {bar && (
          <div
            className="tip"
            role="status"
            style={active! < bars.length / 2 ? { left: `${((active! + 1) / bars.length) * 100}%` } : { right: `${(1 - active! / bars.length) * 100}%` }}
          >
            <b>{label(active!)}</b>
            {LEVELS.map(([level, , word], place) => (
              <span key={level}>
                <i className={`key ${level}`} /> {word === "other" ? `${bar[place]} info` : many(bar[place], word)}
              </span>
            ))}
          </div>
        )}
        <small className="most">{most.toLocaleString()}</small>
      </div>
      <figcaption>
        <span>{label(0)}</span>
        <span>{label(Math.floor(bars.length / 2))}</span>
        <span>{label(bars.length - 1)}</span>
      </figcaption>
    </figure>
  );
}

/** The whole text, at first without the steps inside libraries. */
function Full({ text, brief }: { text: string; brief: string }) {
  const [whole, setWhole] = useState(false);
  return (
    <>
      <pre tabIndex={0}>{whole ? text : brief}</pre>
      <div className="row">
        <Copy text={text} />
        {brief !== text && (
          <button type="button" onClick={() => setWhole(!whole)}>
            {whole ? "Show less" : "Show every line"}
          </button>
        )}
      </div>
    </>
  );
}

function ProblemCard({ problem }: { problem: Problem }) {
  return (
    <details className="problem">
      <summary>
        <b>{problem.title}</b>
        <span className="soft">
          {[
            problem.where,
            problem.requests.join(", "),
            problem.page && `Page ${problem.page}`,
            `${problem.count > 1 ? `${problem.count.toLocaleString()} times, last ` : ""}${when(problem.last)}`,
          ]
            .filter(Boolean)
            .join(" · ")}
        </span>
        {problem.hint && <span className="hint">{problem.hint}</span>}
      </summary>
      <div className="whole">
        <Full text={problem.text} brief={problem.brief} />
      </div>
    </details>
  );
}

const Row = memo(
  function Row({ entry }: { entry: LogEntry }) {
    const [open, setOpen] = useState(false);
    const { request } = entry;
    const first = entry.title || entry.text.split("\n")[0];
    const details = [
      ["Where", entry.where],
      ["Page", entry.page],
      ["Visitor", request?.visitor],
      ["Browser", request?.browser],
      ["Time it took", request?.ms == null ? "" : `${request.ms.toLocaleString()} ms`],
    ].filter(([, value]) => value);
    return (
      <li className={`${entry.level}${open ? " open" : ""}`}>
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
          <time>{when(entry.time)}</time>
          <span className="from">{SOURCE[entry.source]}</span>
          <span className="said">
            {entry.level !== "info" && <em>{entry.level === "error" ? "Error" : "Warning"}</em>}
            {first}
            {request && <b className="code">{request.status}</b>}
            {entry.where && <small>{entry.where}</small>}
          </span>
        </button>
        {open && (
          <div className="whole">
            {entry.hint && <p>{entry.hint}</p>}
            {details.length > 0 && (
              <dl>
                {details.map(([name, value]) => [
                  <dt key={name}>{name}</dt>,
                  <dd key={`${name}-value`}>{value}</dd>,
                ])}
              </dl>
            )}
            {!request?.visitor && <Full text={entry.text} brief={entry.brief} />}
          </div>
        )}
      </li>
    );
  },
  (old, next) => old.entry.id === next.entry.id && old.entry.text === next.entry.text,
);

/** The logs of one part of a project. */
export function LogsPage({ name, first = "" }: { name: string; first?: string }) {
  const [range, setRange] = useState<string>("86400");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [source, setSource] = useState(first);
  const [typed, setTyped] = useState("");
  const [words, setWords] = useState("");
  const [levels, setLevels] = useState<Level[]>(["error", "warning", "info"]);
  const [live, setLive] = useState(true);
  const [limit, setLimit] = useState(PAGE);
  const [all, setAll] = useState(false);
  const [found, setFound] = useState<LogResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [again, setAgain] = useState(0);
  const act = useAction();

  useEffect(() => {
    const timer = setTimeout(() => setWords(typed.trim()), 250);
    return () => clearTimeout(timer);
  }, [typed]);

  const ended = range === "custom" && Boolean(to);
  const following = live && !ended;
  useEffect(() => {
    let current = true;
    let timer = 0;
    const seconds = (value: string) => (value ? String(new Date(value).getTime() / 1000) : "");
    const ask: Record<string, string> = { source, q: words, levels: levels.join(","), limit: String(limit) };
    if (range === "custom") Object.assign(ask, { from: seconds(from), to: seconds(to) });
    else if (range !== "all") ask.last = range;
    const load = async () => {
      if (!document.hidden || !timer) {
        try {
          const next = await api.searchLogs(name, ask);
          if (!current) return;
          setFound(next);
          setError(null);
        } catch (reason) {
          if (current) setError((reason as Error).message);
        }
      }
      if (current && following) timer = window.setTimeout(load, 2000);
    };
    void load();
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [name, range, from, to, source, words, levels, limit, following, again]);

  const choose = (value: string) => {
    setLimit(PAGE);
    if (value === "custom" && !from) {
      setFrom(field(Date.now() / 1000 - 86_400));
      setTo("");
    }
    setRange(value);
  };
  const zoom = (start: number, end: number) => {
    setLimit(PAGE);
    setFrom(field(start));
    setTo(field(end));
    setRange("custom");
  };
  const toggle = (level: Level) => {
    const next = levels.includes(level) ? levels.filter((item) => item !== level) : [...levels, level];
    setLevels(next.length ? next : ["error", "warning", "info"]);
  };
  const problems = levels.includes("error") ? (found?.problems ?? []) : [];

  return (
    <section className="logs">
      <div className="filters">
        <select aria-label="Time" value={range} onChange={(event) => choose(event.target.value)}>
          {RANGES.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
        <select aria-label="Source" value={source} onChange={(event) => setSource(event.target.value)}>
          <option value="">All sources</option>
          {(found?.sources ?? (first ? [first] : [])).map((kind) => (
            <option key={kind} value={kind}>
              {SOURCES[kind]}
            </option>
          ))}
        </select>
        <input
          type="search"
          aria-label="Search"
          placeholder="Search, or -word to leave out"
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
        />
        <button type="button" aria-pressed={following} disabled={ended} className="live" onClick={() => setLive(!live)}>
          <i aria-hidden="true" />
          Live
        </button>
      </div>
      {range === "custom" && (
        <div className="filters dates">
          <label>
            From
            <input type="datetime-local" step="1" value={from} onChange={(event) => setFrom(event.target.value)} />
          </label>
          <label>
            To
            <input type="datetime-local" step="1" value={to} onChange={(event) => setTo(event.target.value)} />
          </label>
          <button type="button" onClick={() => choose("86400")}>
            Back to last 24 hours
          </button>
        </div>
      )}
      {error && <Notice tone="bad">{error}</Notice>}
      {!found ? (
        !error && <p className="soft">Loading…</p>
      ) : (
        <>
          <div className="levels" role="group" aria-label="Levels">
            {LEVELS.map(([level, label]) => (
              <button key={level} type="button" aria-pressed={levels.includes(level)} onClick={() => toggle(level)}>
                <i className={`key ${level}`} aria-hidden="true" />
                {label} <b>{found.counts[level].toLocaleString()}</b>
              </button>
            ))}
          </div>
          <Volume found={found} onPick={zoom} />

          {problems.length > 0 && (
            <div className="problems">
              <h2>What went wrong</h2>
              {problems.slice(0, all ? undefined : 4).map((problem) => (
                <ProblemCard key={`${problem.source} ${problem.title} ${problem.where}`} problem={problem} />
              ))}
              {problems.length > 4 && !all && (
                <button type="button" className="link" onClick={() => setAll(true)}>
                  Show {problems.length - 4} more
                </button>
              )}
            </div>
          )}

          {found.entries.length > 0 ? (
            <div className="entries">
              <div className="row">
                <h2>{found.matching === 1 ? "1 entry" : `${found.matching.toLocaleString()} entries`}</h2>
                <span className="soft">Newest first</span>
                <Copy
                  label={found.matching > found.entries.length ? `Copy newest ${found.entries.length}` : "Copy all"}
                  text={found.entries.map((entry) => `${entry.time ? field(entry.time) : ""} ${entry.text}`.trim()).join("\n")}
                />
              </div>
              <ol>
                {found.entries.map((entry) => (
                  <Row key={entry.id} entry={entry} />
                ))}
              </ol>
              {found.matching > found.entries.length && limit < 5000 && (
                <button type="button" onClick={() => setLimit(limit + 500)}>
                  Show older
                </button>
              )}
            </div>
          ) : (
            <div className="none">
              <p>{words || source || levels.length < 3 ? "Nothing matches these filters." : "Nothing happened in this time."}</p>
              {range !== "all" && found.oldest !== null && (
                <button type="button" onClick={() => choose("all")}>
                  Show all time
                </button>
              )}
            </div>
          )}
        </>
      )}
      {found?.browser_errors != null && (
        <label className="check">
          <input
            type="checkbox"
            checked={found.browser_errors}
            disabled={act.busy}
            onChange={(event) => {
              const on = event.target.checked;
              void act.run(() => api.browserErrors(name, on)).then(() => setAgain(again + 1));
            }}
          />
          <span>
            Collect errors from visitors' browsers
            <small>Adds a small script to your pages while they are served. What it collects stays on this computer.</small>
          </span>
        </label>
      )}
      {act.error && <Notice tone="bad">{act.error}</Notice>}
    </section>
  );
}
