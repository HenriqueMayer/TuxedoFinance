import { useQuery } from "@tanstack/react-query";
import { type Connection, connectionsQuery, useReadBanks } from "../data/connections";
import { useMessages } from "../i18n";
import { formMessage } from "../lib/errors";
import { sessionQuery } from "../session";
import { BankIcon, RefreshIcon } from "../ui/icons";
import { OpenWindow } from "../windows/host";
import { useInstant } from "../windows/security";
import { Alert } from "../windows/wallet";

/**
 * The connected banks on Home: one button reads all of them, and each bank says
 * how its last read went and what waits for the review. Without a bank service
 * in the installation there is nothing here.
 */
export function Banks() {
  const t = useMessages();
  const offered = useQuery(sessionQuery).data?.connects_banks ?? false;
  const { data } = useQuery({ ...connectionsQuery, enabled: offered });
  const read = useReadBanks();
  if (!offered || !data) return null;

  // A bank without an account chosen has nothing to read.
  const linked = data.connections.filter((bank) =>
    bank.accounts.some((account) => account.target !== null),
  );
  if (linked.length === 0) {
    return (
      <p className="mt-3">
        <OpenWindow w="connections" className="action">
          <BankIcon />
          {data.connections.length === 0 ? t.connections.add : t.connections.title}
        </OpenWindow>
      </p>
    );
  }
  const waiting = linked.some((bank) => bank.accounts.some((item) => item.reviews.length > 0));
  const failed = linked.some((bank) => bank.problem !== "");
  return (
    <section aria-label={t.connections.title} className="mt-4 grid grid-cols-1 gap-2">
      <button
        type="button"
        className="button-quiet w-fit"
        disabled={read.isPending}
        onClick={() => read.mutate(linked.map((bank) => bank.id))}
      >
        <RefreshIcon />
        {read.isPending ? t.connections.reading : t.connections.refresh}
      </button>
      <Alert message={formMessage(read.error, t)} />
      <ul className="grid grid-cols-1 gap-2">
        {linked.map((bank) => (
          <Bank key={bank.id} bank={bank} />
        ))}
      </ul>
      <p role="status" className="text-sm text-muted">
        {read.isSuccess && !waiting && !failed && t.connections.nothingNew}
      </p>
    </section>
  );
}

function Bank(props: { bank: Connection }) {
  const t = useMessages();
  const instant = useInstant();
  const { bank } = props;
  return (
    <li className="grid grid-cols-1 gap-1 text-sm">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="min-w-0 truncate font-medium">{bank.name}</span>
        <span className="text-muted">
          {bank.good_at ? t.connections.goodAt(instant(bank.good_at)) : t.connections.neverRead}
        </span>
        {bank.accounts.flatMap((account) =>
          account.reviews.map((review) => (
            <OpenWindow key={review.id} w={`import:${review.id}`} className="action">
              {account.name} · {t.connections.review(review.rows)}
            </OpenWindow>
          )),
        )}
      </div>
      <Alert message={bank.problem} />
    </li>
  );
}
