import { useQuery, useSuspenseQuery } from "@tanstack/react-query";
import { useState } from "react";
import { connectionsQuery } from "../data/connections";
import { useMessages } from "../i18n";
import { sessionQuery } from "../session";
import { CheckIcon, PlusIcon } from "../ui/icons";
import { NewConnection } from "./connections";
import { OpenWindow } from "./host";
import { Title } from "./security";

/** The first steps of a new owner: every bank first, and then what they need here. */
export function StartWindow() {
  const t = useMessages();
  const offered = useQuery(sessionQuery).data?.connects_banks ?? false;
  return (
    <div className="grid grid-cols-1 gap-8">
      {offered && <WithBanks />}
      <section className="grid grid-cols-1 gap-3">
        <Title>{t.start.byHand}</Title>
        <p className="text-sm text-muted">{t.start.byHandHelp}</p>
        <OpenWindow w="new-account" className="action w-fit">
          <PlusIcon />
          {t.firstAccount.create}
        </OpenWindow>
      </section>
    </div>
  );
}

function WithBanks() {
  const t = useMessages();
  const { data } = useSuspenseQuery(connectionsQuery);
  const [adding, setAdding] = useState(false);
  const banks = data.connections;
  const waiting = banks.flatMap((bank) => bank.accounts).some((item) => item.target === null);
  return (
    <>
      <section className="grid grid-cols-1 gap-3">
        <Title>{t.start.banks}</Title>
        <p className="text-sm text-muted">{t.start.banksHelp}</p>
        <ul className="grid grid-cols-1 gap-2">
          {banks.map((bank) => (
            <li key={bank.id} className="flex items-center gap-2">
              <CheckIcon />
              <span className="min-w-0 truncate">{t.connections.connected(bank.name)}</span>
            </li>
          ))}
        </ul>
        {adding || banks.length === 0 ? (
          <NewConnection onDone={() => setAdding(false)} />
        ) : (
          <button type="button" className="action w-fit" onClick={() => setAdding(true)}>
            <PlusIcon />
            {t.connections.another}
          </button>
        )}
      </section>
      <section className="grid grid-cols-1 gap-3">
        <Title>{t.start.create}</Title>
        <p className="text-sm text-muted">{t.start.createHelp}</p>
        {waiting ? (
          <OpenWindow w="setup" className="button-primary w-fit">
            {t.start.preview}
          </OpenWindow>
        ) : (
          <p className="text-sm">{banks.length === 0 ? t.start.first : t.start.done}</p>
        )}
      </section>
    </>
  );
}
