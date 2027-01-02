import { describe, expect, it } from "vitest";
import { choiceOf, type LineRow } from "./review";

const row = (changes: Partial<LineRow>) =>
  ({ action: "", category_id: null, new_category: "", ...changes }) as LineRow;

describe("choiceOf", () => {
  it("says what every row has in common", () => {
    const market = row({ action: "CREATE", category_id: 7 });
    expect(choiceOf([market, market])).toBe("7");
    expect(choiceOf([market, row({})])).toBe("mixed");
    expect(choiceOf([row({}), row({})])).toBe("");
    expect(choiceOf([row({ new_category: "rent" })])).toBe("new:rent");
    expect(choiceOf([row({ action: "SKIP" })])).toBe("skip");
    expect(choiceOf([row({ action: "MATCH" })])).toBe("recorded");
  });

  it("follows the first installment of a purchase", () => {
    const plan = row({ action: "PLAN", category_id: 7 });
    expect(choiceOf([plan, row({ action: "JOIN" })])).toBe("7");
    expect(choiceOf([row({ action: "JOIN" })])).toBe("recorded");
  });
});
