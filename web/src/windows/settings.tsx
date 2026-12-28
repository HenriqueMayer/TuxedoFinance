import { useSuspenseQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { setLanguage, useLanguage, useMessages } from "../i18n";
import { setTheme, useTheme } from "../lib/theme";
import { sessionQuery, useSavePreferences, useSignOut } from "../session";
import {
  BackupIcon,
  BankIcon,
  ChevronRightIcon,
  LockIcon,
  RecordsIcon,
  TagIcon,
} from "../ui/icons";
import { Segmented } from "../ui/Segmented";
import { OpenWindow } from "./host";

const ROW_LINK =
  "flex items-center gap-2.5 text-sm font-medium transition-colors duration-150 hover:text-accent-ink";

export function SettingsWindow() {
  const t = useMessages();
  const language = useLanguage();
  const theme = useTheme();
  const navigate = useNavigate();
  const { data: session } = useSuspenseQuery(sessionQuery);
  const signOut = useSignOut();

  const save = useSavePreferences();

  const preferences = session.preferences;
  if (!session.user || !preferences) return null;

  return (
    <div className="grid grid-cols-1 gap-5">
      {/* One row for each choice: the name on the left, a small control on the right. */}
      <div className="divide-y divide-line *:py-3.5 *:first:pt-0">
        <Segmented
          inline
          label={t.settings.language}
          value={language}
          onChange={setLanguage}
          options={[
            { value: "en", label: "English" },
            { value: "pt-BR", label: "Português" },
          ]}
        />
        <Segmented
          inline
          label={t.settings.theme}
          value={theme}
          onChange={setTheme}
          options={[
            { value: "light", label: t.settings.light },
            { value: "dark", label: t.settings.dark },
          ]}
        />
        <Segmented
          inline
          label={t.settings.numberFormat}
          value={preferences.number_format}
          onChange={(value) => save.mutate({ number_format: value })}
          // An example number shows each format: the thousands and the decimals.
          options={[
            { value: "COMMA", label: "1.234,56" },
            { value: "POINT", label: "1,234.56" },
          ]}
        />
        <Segmented
          inline
          label={t.settings.dateFormat}
          value={preferences.date_format}
          onChange={(value) => save.mutate({ date_format: value })}
          // An example date shows each order without letters to decode.
          options={[
            { value: "DMY", label: "31/12/2026" },
            { value: "MDY", label: "12/31/2026" },
          ]}
        />
        <OpenWindow w="categories" className={ROW_LINK}>
          <TagIcon />
          {t.categories.manage}
          <span className="ml-auto text-muted">
            <ChevronRightIcon />
          </span>
        </OpenWindow>
        {session.connects_banks && (
          <OpenWindow w="connections" className={ROW_LINK}>
            <BankIcon />
            {t.connections.title}
            <span className="ml-auto text-muted">
              <ChevronRightIcon />
            </span>
          </OpenWindow>
        )}
        <OpenWindow w="security" className={ROW_LINK}>
          <LockIcon />
          {t.security.title}
          <span className="ml-auto text-muted">
            <ChevronRightIcon />
          </span>
        </OpenWindow>
        <OpenWindow w="records" className={ROW_LINK}>
          <RecordsIcon />
          {t.records.title}
          <span className="ml-auto text-muted">
            <ChevronRightIcon />
          </span>
        </OpenWindow>
        {session.manages_backups && (
          <OpenWindow w="backup" className={ROW_LINK}>
            <BackupIcon />
            {t.backup.title}
            <span className="ml-auto text-muted">
              <ChevronRightIcon />
            </span>
          </OpenWindow>
        )}
      </div>
      {save.isError && (
        <p role="alert" className="text-sm text-negative">
          {t.settings.saveFailed}
        </p>
      )}
      <div className="flex items-center justify-between gap-4 border-t border-line pt-5">
        <p className="text-sm text-muted">
          {t.settings.signedInAs}{" "}
          <span className="font-medium text-ink">{session.user.username}</span>
        </p>
        <button
          type="button"
          className="action"
          disabled={signOut.isPending}
          onClick={() =>
            signOut.mutate(undefined, {
              onSuccess: () => navigate({ to: "/login", replace: true }),
            })
          }
        >
          {t.nav.signOut}
        </button>
      </div>
    </div>
  );
}
