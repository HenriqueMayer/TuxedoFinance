/**
 * The day on which every journey happens. The server, the browser and the
 * journeys use it, so the date of a run changes no result: a purchase of today
 * is before the closing day of its card, and the month has days behind it.
 */
export const TODAY = "2026-11-10";

/** Noon of the day, in the financial time zone of the server. */
export const NOON = `${TODAY}T12:00:00-03:00`;

/** The day as a `Date` at noon of this computer, for calendar arithmetic. */
export function today(): Date {
  const [year = 1970, month = 1, day = 1] = TODAY.split("-").map(Number);
  return new Date(year, month - 1, day, 12);
}

export const FIRST_PORT = 8765;

/** The address of the server of a worker: each one has its own database. */
export const serverAddress = (worker: number) => `http://127.0.0.1:${FIRST_PORT + worker}`;
