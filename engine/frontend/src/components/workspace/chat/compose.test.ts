import { compose, placeName, takeApart, type Part } from "./compose";

const part = (over: Partial<Part> = {}): Part => ({ path: "src/main.c", first_line: null, last_line: null, text: "int a;\n", unsaved: false, ...over });

test("a question without files is sent as it was typed, without the space around it", () => {
  expect(compose("\n  \n  Why?\n\n    indented\n \n", [])).toEqual({ text: "  Why?\n\n    indented", attachments: [] });
});

test("every file follows as a block under its place; the marks cover exactly these parts", () => {
  const q = compose("Why? \u{1F600}", [part(), part({ path: "inc/uart.h", first_line: 3, last_line: 4, text: "a\nb", unsaved: true }), part({ path: "Makefile", first_line: 7, last_line: 7, text: "" })]);
  expect(q.text).toBe("Why? \u{1F600}\n\nsrc/main.c:\n```c\nint a;\n```\n\ninc/uart.h, lines 3-4 (from the editor, not saved yet):\n```h\na\nb\n```\n\nMakefile, line 7:\n```\n```");
  expect(q.attachments.map((a) => q.text.slice(a.start, a.end).split("\n")[0])).toEqual(["src/main.c:", "inc/uart.h, lines 3-4 (from the editor, not saved yet):", "Makefile, line 7:"]);
  expect(q.attachments[0]).toEqual({ path: "src/main.c", first_line: null, last_line: null, start: 9, end: 36 });
  expect(q.attachments[2].end).toBe(q.text.length);
});

test("no file can end its block: the fence is longer than every run of backticks inside", () => {
  const fenceOf = (text: string) => /\n(`+)c\n/.exec(compose("x", [part({ text })]).text)![1].length;
  expect(["a", "``", "```\nx\n```", "x ````` y\n```"].map(fenceOf)).toEqual([3, 3, 4, 6]);
  expect(compose("x", [part({ text: "```\n".repeat(200_000) })]).text).toHaveLength("x\n\nsrc/main.c:\n````c\n````".length + 800_000);
});

test("a sent question is taken apart into the words of the Owner and what came from files", () => {
  const q = compose("Why?\n\nReally.", [part(), part({ path: "b.c", first_line: 2, last_line: 2, text: "x" })]);
  expect(takeApart(q)).toEqual({ words: "Why?\n\nReally.", parts: [{ place: "src/main.c", text: "src/main.c:\n```c\nint a;\n```" }, { place: "b.c, line 2", text: "b.c, line 2:\n```c\nx\n```" }] });
  // marks that do not fit the text are ignored, and nothing of it is lost
  const mark = { path: "a.c", first_line: null, last_line: null };
  expect(takeApart({ text: "abcdef", attachments: [{ ...mark, start: 4, end: 99 }, { ...mark, start: 1, end: 3 }, { ...mark, start: 2, end: 4 }] })).toEqual({ words: "adef", parts: [{ place: "a.c", text: "bc" }] });
});

test("places are named in words", () => {
  const at = (first_line: number | null, last_line: number | null) => placeName({ path: "a.c", first_line, last_line });
  expect([at(null, null), at(3, 3), at(3, null), at(3, 9)]).toEqual(["a.c", "a.c, line 3", "a.c, line 3", "a.c, lines 3-9"]);
});
