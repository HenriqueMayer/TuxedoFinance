import { afterEach, expect, test } from "vitest";
import {
  editableAmount,
  editableDecimal,
  finishedAmount,
  formatAmount,
  formatPercent,
  formatQuantity,
  parseAmount,
  parseDecimal,
  pastedAmount,
  setNumberFormat,
  typedAmount,
} from "./money";

// The owner's choice of separators lasts for one test. A comma for decimals is the default.
afterEach(() => setNumberFormat("COMMA"));

test.each([
  ["12", "12.00"],
  ["12,5", "12.50"],
  ["12,50", "12.50"],
  ["1.234,56", "1234.56"],
  ["1.234", "1234.00"],
  ["1.234.567", "1234567.00"],
  ["R$ 1.234,50", "1234.50"],
  [",5", "0.50"],
  ["007", "7.00"],
  ["12.", "12.00"], // The group was not started.
])("%s is %s", (text, expected) => {
  expect(parseAmount(text)).toBe(expected);
});

test.each([
  "",
  "abc",
  "0",
  "0,00",
  "12,345",
  "1,2,3",
  "12.345,678",
  "1.00",
  "12.5",
  "1234.567",
  "1,234.56",
  "1..234",
])("%s is refused", (text) => {
  expect(parseAmount(text)).toBeNull();
});

test("an amount is shown in reais with the separators of the owner", () => {
  expect(formatAmount("1234.5").replace(/\s/g, " ")).toBe("R$ 1.234,50");
  expect(formatAmount("-80.00").replace(/\s/g, " ")).toBe("-R$ 80,00");
});

test("a stored amount is offered for editing and read back as the same amount", () => {
  expect(editableAmount("1234.50")).toBe("1.234,50");
  expect(editableAmount("60.00")).toBe("60,00");
  expect(editableAmount("-1500.00")).toBe("-1.500,00");
  expect(parseAmount(editableAmount("1234.50"))).toBe("1234.50");
});

test("a quantity or a unit price has up to eight decimals after a comma or a dot", () => {
  expect(parseDecimal("2")).toBe("2");
  expect(parseDecimal("0,00012345")).toBe("0.00012345");
  expect(parseDecimal(" 1.234 ")).toBe("1.234");
  expect(parseDecimal("1.234,5")).toBeNull();
  expect(parseDecimal("0.123456789")).toBeNull();
  expect(parseDecimal("0")).toBeNull();
  expect(parseDecimal("-1")).toBeNull();
  expect(parseDecimal("abc")).toBeNull();
});

test("a stored quantity is offered for editing without trailing zeros", () => {
  expect(editableDecimal("150.50000000")).toBe("150,5");
  expect(editableDecimal("2.00000000")).toBe("2");
  expect(editableDecimal("100")).toBe("100");
  expect(parseDecimal(editableDecimal("0.00012345"))).toBe("0.00012345");
  expect(formatQuantity("2.50000000")).toBe("2,5");
});

test("an amount groups its thousands while the owner types", () => {
  // The text and the place of the caret, after each key.
  expect(typedAmount("2", 1)).toMatchObject({ text: "2", caret: 1 });
  expect(typedAmount("200", 3)).toMatchObject({ text: "200", caret: 3 });
  expect(typedAmount("2000", 4)).toMatchObject({ text: "2.000", caret: 5 });
  expect(typedAmount("2.0000", 6)).toMatchObject({ text: "20.000", caret: 6 });
  expect(typedAmount("1234567", 7)).toMatchObject({ text: "1.234.567", caret: 9 });
});

test("the decimals of a typed amount stay as typed, two at most", () => {
  expect(typedAmount("2.000,", 6)).toMatchObject({ text: "2.000,", caret: 6 });
  expect(typedAmount("2.000,5", 7)).toMatchObject({ text: "2.000,5", caret: 7 });
  expect(typedAmount("2.000,567", 9)).toMatchObject({ text: "2.000,56", caret: 8 });
  expect(typedAmount(",5", 2)).toMatchObject({ text: "0,5", caret: 3 });
  // A second decimal separator is not kept.
  expect(typedAmount("1,2,3", 5)).toMatchObject({ text: "1,23", caret: 4 });
});

test("the caret stays beside the digit that the owner changed", () => {
  // A digit typed in the middle: "2.000" with a 5 after the 2.
  expect(typedAmount("25.000", 2)).toMatchObject({ text: "25.000", caret: 2 });
  // A digit deleted in the middle: "12.345" without the 2.
  expect(typedAmount("1.345", 1)).toMatchObject({ text: "1.345", caret: 1 });
  expect(typedAmount("1345", 1)).toMatchObject({ text: "1.345", caret: 1 });
});

test("letters and leading zeros leave a typed amount", () => {
  expect(typedAmount("R$ 12a", 6).text).toBe("12");
  expect(typedAmount("007", 3).text).toBe("7");
  expect(typedAmount("0", 1).text).toBe("0");
  expect(typedAmount("", 0)).toMatchObject({ text: "", caret: 0 });
});

test("a balance can be negative; another amount cannot", () => {
  expect(typedAmount("-1500", 5, true).text).toBe("-1.500");
  expect(typedAmount("-1500", 5).text).toBe("1.500");
  expect(typedAmount("-", 1, true).text).toBe("-");
});

test("a finished amount has its two decimals", () => {
  expect(finishedAmount("2000")).toBe("2.000,00");
  expect(finishedAmount("2.000,5")).toBe("2.000,50");
  expect(finishedAmount("0")).toBe("0,00");
  expect(finishedAmount("-1500", true)).toBe("-1.500,00");
  // An empty field stays empty: it has a meaning of its own in some forms.
  expect(finishedAmount("")).toBe("");
  expect(finishedAmount("-", true)).toBe("");
});

test("a pasted amount is read with either separator", () => {
  // "1234.56" is one thousand and some, not 123 thousand.
  expect(pastedAmount("1234.56")).toBe("1.234,56");
  expect(pastedAmount("1.234,56")).toBe("1.234,56");
  expect(pastedAmount("R$ 1.234,56")).toBe("1.234,56");
  expect(pastedAmount("12.5")).toBe("12,50");
  expect(pastedAmount("1,234.56")).toBe("1.234,56");
  expect(pastedAmount("abc")).toBe("");
  expect(pastedAmount("0")).toBe("0,00");
  // One comma before three digits can be thousands or decimals: the text stays, and it is refused.
  expect(pastedAmount("1,234")).toBe("1,234");
  expect(parseAmount("1,234")).toBeNull();
});

test("a typed amount that the format cannot mean stays as typed, and is refused", () => {
  // "12.50" is not one thousand and some, nor a guess of twelve and a half.
  for (const text of ["1.00", "12.50", "12.5"]) {
    expect(finishedAmount(text)).toBe(text);
    expect(parseAmount(text)).toBeNull();
  }
  expect(finishedAmount("1.")).toBe("1,00");
});

test("a thousands separator that the owner types stays where it was typed", () => {
  setNumberFormat("POINT");
  const typed = (text: string) => typedAmount(text, text.length, false, true);
  // The key is seen at once, and the number goes on from it.
  expect(typed("1,")).toEqual({ text: "1,", caret: 2, manual: true });
  expect(typed("1,0")).toEqual({ text: "1,0", caret: 3, manual: true });
  expect(typed("1,00")).toEqual({ text: "1,00", caret: 4, manual: true });
  // Three digits complete the group: the text is the one that the field writes itself.
  expect(typed("1,000")).toEqual({ text: "1,000", caret: 5, manual: false });
  expect(typed("1,000,")).toEqual({ text: "1,000,", caret: 6, manual: true });
  // A fourth digit does not fit the group: the field groups again.
  expect(typed("1,0000")).toEqual({ text: "10,000", caret: 6, manual: false });
  // The decimals end the typing of the whole part.
  expect(typed("1,5.")).toEqual({ text: "15.", caret: 3, manual: false });
  // A separator has a digit before it.
  expect(typed(",")).toEqual({ text: "", caret: 0, manual: false });
  expect(typed("1,,")).toEqual({ text: "1,", caret: 2, manual: true });
  // The same with a point for thousands.
  setNumberFormat("COMMA");
  expect(typed("1.")).toEqual({ text: "1.", caret: 2, manual: true });
});

test("a separator that the field wrote is not kept as a typed one", () => {
  // "2.000" without its last digit is 200, not "2.00".
  expect(typedAmount("2.00", 4).text).toBe("200");
  setNumberFormat("POINT");
  expect(typedAmount("1,", 2).text).toBe("1");
});

test("with a decimal point chosen, every amount is written and read with it", () => {
  setNumberFormat("POINT");
  // The symbol and its place stay.
  expect(formatAmount("1234.50").replace(/\s/g, " ")).toBe("R$ 1,234.50");
  expect(formatAmount("-80.00").replace(/\s/g, " ")).toBe("-R$ 80.00");
  expect(typedAmount("2000", 4)).toMatchObject({ text: "2,000", caret: 5 });
  expect(finishedAmount("2000")).toBe("2,000.00");
  expect(finishedAmount("1234.5")).toBe("1,234.50");
  expect(finishedAmount("1,00")).toBe("1,00");
  expect(editableAmount("1234.50")).toBe("1,234.50");
  expect(parseAmount("2,000.50")).toBe("2000.50");
  expect(parseAmount("1,234")).toBe("1234.00");
  // A comma only groups, and "1,00" has no group of three.
  expect(parseAmount("1,00")).toBeNull();
  expect(parseAmount("0.50")).toBe("0.50");
  expect(parseAmount("1.5.5")).toBeNull();
  expect(parseAmount("1.555")).toBeNull();
  expect(editableDecimal("150.50000000")).toBe("150.5");
  expect(formatPercent("12.5")).toBe("12.5%");
  expect(formatQuantity("1234.5")).toBe("1,234.5");
});

test("with a decimal comma, a percentage and a quantity are written with it too", () => {
  expect(formatPercent("12.5")).toBe("12,5%");
  expect(formatQuantity("1234.5")).toBe("1.234,5");
});
