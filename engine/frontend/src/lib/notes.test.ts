import { age, daysSince, size, sourceLink, startOf } from "./notes";

const at = (y: number, m: number, d: number, h = 12) => new Date(y, m - 1, d, h);

test("how old a note is, in calendar days", () => {
  const now = at(2026, 12, 29, 1);
  const say = (d: Date) => age(d.toISOString(), now);
  expect([at(2026, 12, 29, 0), at(2026, 12, 28, 23), at(2026, 12, 27), at(2026, 12, 16), at(2026, 12, 15), at(2026, 11, 1), at(2026, 10, 30), at(2025, 12, 29), at(2024, 12, 1)].map(say))
    .toEqual(["today", "yesterday", "2 days ago", "13 days ago", "2 weeks ago", "8 weeks ago", "2 months ago", "12 months ago", "2 years ago"]);
  expect(daysSince(at(2026, 12, 30).toISOString(), now)).toBe(0); // the clock was set back
});

test("a note starts with whole lines of a comment", () => {
  expect(startOf("  We keep SQLite.\n", 600)).toBe("We keep SQLite.");
  expect(startOf("one two\nthree four\nfive", 18)).toBe("one two\nthree four");
  expect(startOf("one two\nthree four\nfive", 17)).toBe("one two");
  expect(startOf("a long line without an end", 12)).toBe("a long line");
  expect(size("\u{1f600}a")).toBe(2);
});

test("where a note is from", () => {
  expect(sourceLink({ thread_ref: { project_id: "p", log_id: "main", thread_id: "AGENT-004" }, comment: 2, name: "Codex", time: "24-10 07:13" })).toBe("/threads/p/main/AGENT-004#comment-2");
});
