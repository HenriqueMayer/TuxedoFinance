import { useState } from "react";
import { useMessages } from "../i18n";
import { deleteUser, leave } from "../session";
import { Title, WithPassword } from "./security";

/** The records of the owner: a file with all of them, and the end of all of them. */
export function RecordsWindow() {
  const t = useMessages();
  const [deleting, setDeleting] = useState(false);
  return (
    <div className="grid grid-cols-1 gap-8">
      <section className="grid grid-cols-1 gap-3">
        <Title>{t.records.export}</Title>
        <p className="text-sm text-muted">{t.records.exportHelp}</p>
        {/* The demonstration has no server that could write the file. */}
        {import.meta.env.MODE !== "demo" && (
          <a className="button-primary w-fit" href="/api/session/records" download>
            {t.records.download}
          </a>
        )}
      </section>
      <section className="grid grid-cols-1 gap-3">
        <Title>{t.records.delete}</Title>
        <p className="text-sm text-muted">{t.records.deleteHelp}</p>
        {deleting ? (
          <WithPassword
            danger
            help={t.records.noWayBack}
            submit={t.records.confirm}
            action={deleteUser}
            onDone={leave}
          />
        ) : (
          <button type="button" className="action w-fit" onClick={() => setDeleting(true)}>
            {t.records.delete}
          </button>
        )}
      </section>
    </div>
  );
}
