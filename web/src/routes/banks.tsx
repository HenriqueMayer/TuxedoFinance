import { useQuery } from "@tanstack/react-query";
import { type Connection, connectionsQuery } from "../data/connections";
import { useMessages } from "../i18n";
import { sessionQuery } from "../session";
import { BankIcon } from "../ui/icons";
import { linkedBanks, RefreshBanks } from "../windows/connections";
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
  if (!offered || !data) return null;

  // A bank without an account chosen has nothing to read.
  const linked = linkedBanks(data.connections);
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
  return (
    <section aria-label={t.connections.title} className="mt-4 grid grid-cols-1 gap-2">
      <RefreshBanks />
      <ul className="grid grid-cols-1 gap-2">
        {linked.map((bank) => (
          <Bank key={bank.id} bank={bank} />
        ))}
      </ul>
      {data.changed.length > 0 && (
        <OpenWindow w="connections" className="action w-fit">
          {t.connections.changedCount(data.changed.length)}
        </OpenWindow>
      )}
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
