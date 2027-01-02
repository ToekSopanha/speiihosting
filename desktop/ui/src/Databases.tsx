import type { Database } from "./api";
import { Dot, Notice } from "./parts";
import type { Tone } from "./status";

const STATES: Record<Database["state"], [Tone, string]> = {
  connected: ["good", "Connected"],
  running: ["good", "Running"],
  online: ["good", "Not on this computer"],
  off: ["bad", "Not running"],
  unknown: ["off", "Address not found"],
};

function Line({ database }: { database: Database }) {
  const [tone, words] = STATES[database.state];
  return (
    <span className="database">
      <b>
        {database.kind}
        {database.name && ` "${database.name}"`}
      </b>
      <Dot tone={tone} /> {words}
    </span>
  );
}

/** In the details of a project that is hosted. */
export function DatabaseRow({ databases }: { databases: Database[] }) {
  if (!databases.length) return null;
  return (
    <>
      <dt>Database</dt>
      <dd>
        {databases.map((database) => (
          <Line key={`${database.kind} ${database.port} ${database.name}`} database={database} />
        ))}
      </dd>
    </>
  );
}

/** Before a project is added: is its database there? */
export function DatabaseCheck(props: { databases: Database[]; advice: string[]; busy: boolean; onCheck: () => void }) {
  const { databases, advice } = props;
  const off = databases.find((database) => database.state === "off");
  if (!databases.length && !advice.length) return null;
  return (
    <section>
      <h2>Database</h2>
      {databases.map((database) => (
        <Line key={`${database.kind} ${database.port} ${database.name}`} database={database} />
      ))}
      {off ? (
        <div className="row">
          <span>{off.sure ? off.help : `If your project needs ${off.kind}, start it first.`}</span>
          <button type="button" disabled={props.busy} onClick={props.onCheck}>
            Check again
          </button>
        </div>
      ) : (
        !advice.length &&
        databases.some((database) => database.local) && (
          <p className="soft">Your hosted project uses the same data as your project folder.</p>
        )
      )}
      {advice.map((text) => (
        <Notice key={text} tone="info">
          {text}
        </Notice>
      ))}
    </section>
  );
}
