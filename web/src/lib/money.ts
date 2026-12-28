/**
 * Amounts travel as decimal strings ("120.50") and are never calculated on in
 * the client. This module only shows them and reads what the owner types.
 */

const formatter = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });

/** How numbers are written: 1.234,56 (COMMA) or 1,234.56 (POINT). */
export type NumberFormat = "COMMA" | "POINT";

let chosen: NumberFormat = "COMMA";

/** Set how every number is written and read. The shell sets it before its pages render. */
export function setNumberFormat(format: NumberFormat): void {
  chosen = format;
}

/** The locale that writes a plain number as the owner chose. */
function numberLocale(): string {
  return chosen === "COMMA" ? "pt-BR" : "en-US";
}

/**
 * Show an amount in reais, for example "R$ 1.234,50". The symbol and its
 * place are the same in every interface language; the separators are the
 * owner's choice.
 */
export function formatAmount(amount: string): string {
  const { decimal, group } = amountSeparators();
  return formatter
    .formatToParts(Number(amount))
    .map((part) => (part.type === "group" ? group : part.type === "decimal" ? decimal : part.value))
    .join("");
}

/**
 * Read a typed amount and return it as a decimal string, or null when it is
 * not a positive amount with at most two decimals.
 *
 * The separators have the meaning that the owner chose: the thousands
 * separator groups three digits, and the decimal separator comes once, before
 * two digits at most. "12.50" with a point for thousands is refused: it can
 * be neither.
 */
export function parseAmount(text: string): string | null {
  const value = readAmount(text);
  return value !== null && Number(value) > 0 ? value : null;
}

/** The decimal string of a typed text, zero too, or null when the format cannot mean it. */
function readAmount(text: string): string | null {
  const { decimal, group } = amountSeparators();
  const [typed = "", cents = "", ...more] = text.replace(/[^\d.,]/g, "").split(decimal);
  // A thousands separator at the end started no group yet.
  const whole = typed.endsWith(group) ? typed.slice(0, -1) : typed;
  const digits = whole.split(group).join("");
  if (whole.includes(group) && whole !== grouped(digits, group)) return null;
  if (more.length > 0 || !/^\d{0,2}$/.test(cents) || (digits === "" && cents === "")) return null;
  return `${digits.replace(/^0+(?=\d)/, "") || "0"}.${cents.padEnd(2, "0")}`;
}

/** Whether a text has digits and is not an amount: the field keeps it as typed. */
export function isUnreadable(text: string): boolean {
  return /\d/.test(text) && readAmount(text) === null;
}

/**
 * Read a pasted amount, which can come with either separator:
 * - "12,5" and "12.5" are twelve and a half.
 * - With both kinds, the last one is the decimal separator: "1.234,56".
 * - One separator before exactly three digits is ambiguous ("1.234"). It is a
 *   thousands separator only if the owner chose it as one; otherwise the text
 *   is refused instead of guessed.
 */
function looseAmount(text: string): string | null {
  const cleaned = text.replace(/[^\d.,]/g, "");
  if (!/\d/.test(cleaned)) return null;

  const lastComma = cleaned.lastIndexOf(",");
  const lastDot = cleaned.lastIndexOf(".");
  let decimalAt = -1;

  if (lastComma >= 0 && lastDot >= 0) {
    decimalAt = Math.max(lastComma, lastDot);
  } else if (lastComma >= 0 || lastDot >= 0) {
    const at = Math.max(lastComma, lastDot);
    const separator = cleaned[at];
    const repeated = cleaned.indexOf(separator as string) !== at;
    const digitsAfter = cleaned.length - at - 1;
    if (repeated) {
      decimalAt = -1; // "1.234.567": the same separator twice groups thousands.
    } else if (digitsAfter === 3) {
      const isThousands = separator === amountSeparators().group;
      if (!isThousands) return null;
    } else {
      decimalAt = at;
    }
  }

  const wholeText = decimalAt >= 0 ? cleaned.slice(0, decimalAt) : cleaned;
  // Thousands separators must be one kind and must group exactly three digits.
  if (/[.,]/.test(wholeText) && !/^\d{1,3}([.,])\d{3}(\1\d{3})*$/.test(wholeText)) return null;
  const whole = wholeText.replace(/[.,]/g, "");
  const cents = decimalAt >= 0 ? cleaned.slice(decimalAt + 1) : "";
  if (!/^\d*$/.test(cents) || cents.length > 2 || (whole === "" && cents === "")) return null;

  const value = `${whole.replace(/^0+(?=\d)/, "") || "0"}.${cents.padEnd(2, "0")}`;
  return Number(value) > 0 ? value : null;
}

/** The decimal separator that the owner chose and the one that groups the thousands. */
export function amountSeparators(): { decimal: string; group: string } {
  return chosen === "COMMA" ? { decimal: ",", group: "." } : { decimal: ".", group: "," };
}

/** "1234567" as "1.234.567". */
function grouped(whole: string, group: string): string {
  return whole.replace(/\B(?=(\d{3})+(?!\d))/g, group);
}

/**
 * Format an amount while the owner types it: "2000" becomes "2.000". The
 * thousands are grouped, the decimals stay as typed (two at most), and
 * letters and leading zeros leave. `caret` is the place of the caret in
 * `text`; the result has its place in the new text, beside the same digit.
 *
 * The decimal separator starts the decimals. The other separator groups:
 * the field writes it by itself. With `manual`, the owner is typing that
 * separator by hand, and it stays where it was typed while the digits after
 * it can still complete a group of three ("1," then "1,0", "1,00", "1,000").
 * The result says in `manual` whether the text still waits for that group.
 *
 * With `signed`, a minus sign at the start is kept: a balance can be negative.
 */
export function typedAmount(
  text: string,
  caret: number,
  signed = false,
  manual = false,
): { text: string; caret: number; manual: boolean } {
  const { decimal, group } = amountSeparators();
  const minusAt = text.trimStart().startsWith("-") ? text.indexOf("-") : -1;
  const negative = signed && minusAt >= 0;

  // The characters that stay, each with its side of the caret.
  type Kept = { char: string; before: boolean };
  let whole: Kept[] = [];
  let cents: Kept[] = [];
  let point: Kept | null = null;
  [...text].forEach((char, index) => {
    const kept = { char, before: index < caret };
    if (/\d/.test(char)) (point ? cents : whole).push(kept);
    else if (char === decimal && !point) point = kept;
    // A typed thousands separator has a digit before it, and comes once.
    else if (char === group && manual && !point && whole.at(-1) && whole.at(-1)?.char !== group) {
      whole.push(kept);
    }
  });
  // Zeros before the first digit that counts leave; one zero alone stays.
  while (whole.length > 1 && whole[0]?.char === "0" && /\d/.test(whole[1]?.char ?? "")) {
    whole = whole.slice(1);
  }
  cents = cents.slice(0, 2);

  const settled = point as Kept | null;
  const digits = whole.filter((kept) => kept.char !== group);
  const number = digits.map((kept) => kept.char).join("");
  const typed = whole.map((kept) => kept.char).join("");
  // The typed separators stay while they can still become the grouping of the number.
  const escaped = group === "." ? "\\." : group;
  const waits =
    manual &&
    !settled &&
    typed !== grouped(number, group) &&
    new RegExp(`^\\d{1,3}(${escaped}\\d{3})*(${escaped}\\d{0,2})?$`).test(typed);

  // ",5" is "0,5": the zero is written for the owner.
  const written = number === "" && settled !== null;
  const shownWhole = waits ? typed : written ? "0" : grouped(number, group);
  const body = `${shownWhole}${settled ? decimal : ""}${cents.map((kept) => kept.char).join("")}`;
  const result = `${negative ? "-" : ""}${body}`;

  // The caret goes after the same number of characters that stayed.
  const stayed = [...(waits ? whole : digits), ...(settled ? [settled] : []), ...cents];
  let wanted = (negative && minusAt < caret ? 1 : 0) + stayed.filter((kept) => kept.before).length;
  if (wanted === 0) return { text: result, caret: 0, manual: waits };
  let place = 0;
  for (let index = 0; index < result.length && wanted > 0; index += 1) {
    const char = result[index] as string;
    // A separator that the field wrote and the zero that it wrote do not count.
    const counts = (waits || char !== group) && !(written && index === (negative ? 1 : 0));
    if (counts) wanted -= 1;
    place = index + 1;
  }
  return { text: result, caret: place, manual: waits };
}

/**
 * Write a typed amount in full when the owner leaves the field: "2000"
 * becomes "2.000,00". A text that is not an amount in the format of the
 * owner stays as typed, so the form can refuse what the owner sees. An empty
 * field stays empty.
 */
export function finishedAmount(text: string, signed = false): string {
  const { decimal } = amountSeparators();
  if (isUnreadable(text)) return text;
  const sign = signed && text.trim().startsWith("-") ? "-" : "";
  const typed = typedAmount(text, text.length).text;
  if (typed === "") return "";
  const [whole = "0", cents = ""] = typed.split(decimal);
  return `${sign}${whole || "0"}${decimal}${cents.padEnd(2, "0")}`;
}

/**
 * Write in full an amount that was pasted, dropped or set by a script. It
 * is read with either separator: "1234.56" and "1.234,56" are the same
 * amount. A text without a digit gives an empty text, and one that can be two
 * amounts stays as it is.
 */
export function pastedAmount(text: string, signed = false): string {
  const { decimal, group } = amountSeparators();
  const read = looseAmount(text);
  if (read === null) return finishedAmount(text, signed);
  const sign = signed && text.trim().startsWith("-") ? "-" : "";
  const [whole = "0", cents = "00"] = read.split(".");
  return `${sign}${grouped(whole, group)}${decimal}${cents}`;
}

/** An amount in the format of the owner, for a message that says how to type one. */
export function amountExample(): string {
  return editableAmount("1234.56");
}

/** Show a stored amount the way its field writes it: "1.234,50". */
export function editableAmount(amount: string): string {
  const { decimal, group } = amountSeparators();
  const negative = amount.startsWith("-");
  const [whole = "0", cents = "00"] = amount.replace("-", "").split(".");
  return `${negative ? "-" : ""}${grouped(whole, group)}${decimal}${cents.padEnd(2, "0")}`;
}

/**
 * Read a typed quantity or unit price: a positive number with at most eight
 * decimals. A comma or a dot is the decimal separator; there is no thousands
 * separator, so "1.234" is one and a fraction.
 */
export function parseDecimal(text: string): string | null {
  const typed = text.trim();
  if (!/^\d+([.,]\d{1,8})?$/.test(typed)) return null;
  const value = typed.replace(",", ".");
  return Number(value) > 0 ? value : null;
}

/** Show a stored quantity or unit price the way the owner types it: no trailing zeros. */
export function editableDecimal(value: string): string {
  const trimmed = value.includes(".") ? value.replace(/0+$/, "").replace(/\.$/, "") : value;
  return chosen === "COMMA" ? trimmed.replace(".", ",") : trimmed;
}

/** Show a quantity with the decimals that it has. */
export function formatQuantity(value: string): string {
  return Number(value).toLocaleString(numberLocale(), { maximumFractionDigits: 8 });
}

/** "12,5%": a percentage that the server calculated, with one decimal. */
export function formatPercent(value: string): string {
  const text = Number(value).toLocaleString(numberLocale(), {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  });
  return `${text}%`;
}
