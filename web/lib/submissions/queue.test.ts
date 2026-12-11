import { describe, expect, it } from "vitest";

import { formatAge, parseTab } from "@/lib/submissions/queue";

describe("parseTab", () => {
  it.each([
    ["review", "review"],
    ["active", "active"],
    ["dead", "dead"],
    ["done", "done"],
    [undefined, "review"],
    ["nonsense", "review"],
    [["dead", "done"], "dead"],
  ] as const)("%o → %s", (value, tab) => {
    expect(parseTab(value as string | string[] | undefined)).toBe(tab);
  });
});

describe("formatAge", () => {
  it.each([
    [0, "0s"],
    [-5, "0s"],
    [45, "45s"],
    [60, "1 min"],
    [12 * 60 + 30, "12 min"],
    [3 * 3600 + 59, "3 h"],
    [2 * 86400 + 10, "2 d"],
  ])("%d seconds → %s", (seconds, text) => {
    expect(formatAge(seconds)).toBe(text);
  });
});
