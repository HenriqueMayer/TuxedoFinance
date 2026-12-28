import { useQueryClient, useSuspenseQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useLanguage, useMessages } from "../i18n";
import { formMessage } from "../lib/errors";
import { backupsQuery, createBackupCode, useRunBackup } from "../session";
import { Title, useInstant, WithPassword } from "./security";
import { Alert } from "./wallet";

const SHOWN = 10;

/** The backups: the code that opens them, the last ones, and a copy to take away. */
export function BackupWindow() {
  const t = useMessages();
  const queryClient = useQueryClient();
  const { data } = useSuspenseQuery(backupsQuery);
  // The code is shown once: it stays here until the owner says that it is kept.
  const [code, setCode] = useState<string | null>(null);
  const [renewing, setRenewing] = useState(false);

  function created(next: string) {
    setRenewing(false);
    setCode(next);
    queryClient.invalidateQueries({ queryKey: backupsQuery.queryKey });
  }

  if (code) {
    return (
      <div className="grid grid-cols-1 gap-4">
        <Title>{t.backup.code}</Title>
        <p className="text-sm">{t.backup.keepCode}</p>
        <p className="amount rounded-(--radius-control) bg-sheet p-4 break-words select-all">
          {code}
        </p>
        <button type="button" className="button-primary w-fit" onClick={() => setCode(null)}>
          {t.backup.kept}
        </button>
      </div>
    );
  }
  if (!data.has_code) {
    return (
      <div className="grid grid-cols-1 gap-4">
        <p className="text-sm">{t.backup.none}</p>
        <p className="text-sm text-muted">{t.backup.codeHelp}</p>
        <WithPassword submit={t.backup.create} action={createBackupCode} onDone={created} />
      </div>
    );
  }
  return (
    <div className="grid grid-cols-1 gap-8">
      <Files />
      <section className="grid grid-cols-1 gap-3">
        <Title>{t.backup.code}</Title>
        <p className="text-sm text-muted">{t.backup.renewHelp}</p>
        {renewing ? (
          <WithPassword submit={t.backup.renew} action={createBackupCode} onDone={created} />
        ) : (
          <button type="button" className="action w-fit" onClick={() => setRenewing(true)}>
            {t.backup.renew}
          </button>
        )}
      </section>
    </div>
  );
}

function Files() {
  const t = useMessages();
  const instant = useInstant();
  const size = useSize();
  const { data } = useSuspenseQuery(backupsQuery);
  const run = useRunBackup();
  return (
    <section className="grid grid-cols-1 gap-3">
      <Title>{t.backup.files}</Title>
      <p className="text-sm text-muted">{t.backup.filesHelp}</p>
      {data.late && <Alert message={t.backup.late} />}
      {data.error && <Alert message={t.backup.failed(data.error)} />}
      {data.files.length === 0 ? (
        <p className="text-sm">{t.backup.empty}</p>
      ) : (
        <ul className="divide-y divide-line border-y border-line">
          {data.files.slice(0, SHOWN).map((file) => (
            <li key={file.name} className="flex items-center justify-between gap-4 py-3">
              <div className="min-w-0">
                <p className="font-medium">{instant(file.at)}</p>
                <p className="text-sm text-muted">
                  {t.backup.kinds[file.kind]} · {size(file.size)}
                </p>
              </div>
              <a
                className="action shrink-0"
                href={`/api/backups/files/${file.name}`}
                download={file.name}
                aria-label={t.backup.downloadOf(instant(file.at))}
              >
                {t.backup.download}
              </a>
            </li>
          ))}
        </ul>
      )}
      <Alert message={formMessage(run.error, t)} />
      <button
        type="button"
        className="button-primary w-fit"
        disabled={run.isPending}
        onClick={() => run.mutate()}
      >
        {t.backup.run}
      </button>
    </section>
  );
}

function useSize() {
  const language = useLanguage();
  return (bytes: number) => {
    const [value, unit] = bytes < 1e6 ? [bytes / 1e3, "kilobyte"] : [bytes / 1e6, "megabyte"];
    const format = { style: "unit", unit, maximumFractionDigits: 1 } as const;
    return new Intl.NumberFormat(language, format).format(value);
  };
}
