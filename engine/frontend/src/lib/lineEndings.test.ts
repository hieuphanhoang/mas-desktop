import { history, undo } from "@codemirror/commands";
import { ChangeSet, EditorState, type ChangeSpec, type TransactionSpec } from "@codemirror/state";
import { mainEnding, withOriginalEndings } from "./lineEndings";

/** Opens `text` as the editor does, applies the edits one after the other, and returns what a save writes. */
function edited(text: string, ...edits: ChangeSpec[]) {
  let state = EditorState.create({ doc: text });
  let changes = ChangeSet.empty(state.doc.length);
  for (const spec of edits) {
    const tr = state.update({ changes: spec });
    changes = changes.compose(tr.changes);
    state = tr.state;
  }
  return { text: withOriginalEndings(text, changes, mainEnding(text)), doc: state.doc.toString() };
}
const lines = (s: string) => s.split(/\r\n?|\n/).join("\n");

test("the most common ending wins, and a text without line breaks gets \\n", () => {
  expect(mainEnding("a\nb\n")).toBe("\n");
  expect(mainEnding("a\r\nb\r\nc\n")).toBe("\r\n");
  expect(mainEnding("a\rb\rc\n")).toBe("\r");
  expect(mainEnding("one line")).toBe("\n");
  expect(mainEnding("")).toBe("\n");
});

test.each([["LF", "\n"], ["CRLF", "\r\n"], ["CR", "\r"]])("%s: untouched, edited and new lines all keep the ending of the file", (_name, eol) => {
  const text = ["int a;", "int b;", "int c;", ""].join(eol);
  expect(edited(text).text).toBe(text);
  // "int b;" starts at 7 in the editor, whatever the ending is
  expect(edited(text, { from: 11, to: 12, insert: "x" }).text).toBe(["int a;", "int x;", "int c;", ""].join(eol));
  expect(edited(text, { from: 13, insert: "\nint n;" }).text).toBe(["int a;", "int b;", "int n;", "int c;", ""].join(eol));
  expect(edited(text, { from: 7, to: 14 }).text).toBe(["int a;", "int c;", ""].join(eol));
  expect(edited(text, { from: 0, to: 21, insert: "" }).text).toBe("");
});

test("mixed: each untouched line keeps its own ending and a new line gets the most common one", () => {
  const text = "a\r\nb\nc\rd\r\ne\r\nf";
  expect(edited(text).text).toBe(text);
  expect(edited(text, { from: 4, to: 5, insert: "C" }).text).toBe("a\r\nb\nC\rd\r\ne\r\nf");
  expect(edited(text, { from: 3, insert: "\nnew" }).text).toBe("a\r\nb\r\nnew\nc\rd\r\ne\r\nf");
  expect(edited(text, { from: 11, insert: "!\n" }, { from: 0, insert: "// top\n" }).text).toBe("// top\r\na\r\nb\nc\rd\r\ne\r\nf!\r\n");
});

test("a deleted line brought back by undo keeps the ending it had", () => {
  const text = "a\r\nb\r\nodd\nc\r\nd\r\n";
  let state = EditorState.create({ doc: text, extensions: [history({ newGroupDelay: 0 })] });
  let changes = ChangeSet.empty(state.doc.length);
  const apply = (spec: TransactionSpec) => { const tr = state.update(spec); changes = changes.compose(tr.changes); state = tr.state; };
  apply({ changes: { from: 0, insert: "// new\n" }, userEvent: "input" });
  apply({ changes: { from: 11, to: 15 }, userEvent: "delete" });
  expect(withOriginalEndings(text, changes, "\r\n")).toBe("// new\r\na\r\nb\r\nc\r\nd\r\n");
  undo({ state, dispatch: (tr) => { changes = changes.compose(tr.changes); state = tr.state; } });
  expect(withOriginalEndings(text, changes, "\r\n")).toBe(`// new\r\n${text}`);
});

test("a \\r left next to a \\n still counts as two line breaks", () => {
  const { text, doc } = edited("a\rb\nc\nd\n", { from: 2, to: 3 });
  expect(doc).toBe("a\n\nc\nd\n");
  expect(lines(text)).toBe(doc);
});

test("random edits: the written text always reads back as the text in the editor", () => {
  let seed = 7;
  const random = (n: number) => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed % n; };
  const word = (parts: string[], n: number) => Array.from({ length: random(n) }, () => parts[random(parts.length)]).join("");
  for (let round = 0; round < 400; round++) {
    const text = word(["a", "bc", "\n", "\r\n", "\r", "\r\n"], 14);
    const edits: ChangeSpec[] = [];
    let length = lines(text).length;
    for (let i = random(4); i > 0; i--) {
      const from = random(length + 1), to = Math.min(length, from + random(5)), insert = word(["x", "\n", "a", "yz\n"], 4);
      edits.push({ from, to, insert });
      length += insert.length - (to - from);
    }
    const got = edited(text, ...edits);
    expect(lines(got.text)).toBe(got.doc);
    if (!edits.length) expect(got.text).toBe(text);
  }
});
