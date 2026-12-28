import { filesNamed, placeOf, placesIn } from "./places";

const ROOT = "D:/work/Lamp board";

test("a place in a file is understood in the ways models write it", () => {
  const same = { path: "src/main.c", line: 42 };
  for (const written of ["src/main.c:42", "src\\main.c:42", "./src/main.c:42", "src/main.c:42:7", "src/main.c:42-50", "src/main.c:42–50", "src/main.c#L42", "src/main.c#L42-L50",
    "src/main.c, line 42", "src/main.c line 42", "src/main.c (line 42)", "src/main.c, lines 42-50", "src/main.c lines 42 to 50",
    "D:/work/Lamp board/src/main.c:42", "d:\\work\\lamp board\\src\\main.c:42"]) expect([written, placeOf(written, ROOT)]).toEqual([written, same]);
  expect(placeOf("docs/Read me.md", ROOT)).toEqual({ path: "docs/Read me.md" });
  expect(placeOf("Makefile:12", ROOT)).toEqual({ path: "Makefile", line: 12 });
});

test("what no file of the folder can be is not a place", () => {
  for (const written of ["", "x", "a/b", "uint8_t", "../secret.txt:1", "src/../../x.c:1", ".git/config.txt:1", "C:/Windows/win.ini:3", "\\\\server\\share\\a.c:1", "https://example.com/a.c:4",
    "/etc/hosts.txt:1", "src//main.c:1", "a*.c:3", "main.c:", `${"a".repeat(2000)}.c:1`]) expect([written, placeOf(written, ROOT)]).toEqual([written, null]);
});

test("running text is cut into words and places with a line", () => {
  expect(placesIn("See src/main.c:42 and (inc/uart.h, line 3), not main.c or v1.2:3x.", ROOT)).toEqual([
    "See ", { written: "src/main.c:42", place: { path: "src/main.c", line: 42 } }, " and (", { written: "inc/uart.h, line 3", place: { path: "inc/uart.h", line: 3 } }, "), not main.c or v1.2:3x.",
  ]);
  expect(placesIn("nothing", ROOT)).toEqual(["nothing"]);
  expect(placesIn("", ROOT)).toEqual([]);
});

test("the files an answer names are collected once, from code marks, links and text", () => {
  const answer = "`src/main.c:4` and [the header](inc/uart.h#L2) and [it](<docs/Read%20me.md>), src/main.c:9, `uint8_t`, `Lamp test/a.c`, [web](https://example.com/x.c), ../out.c:3";
  expect(filesNamed(answer, ROOT)).toEqual(["src/main.c", "Lamp test/a.c", "inc/uart.h", "docs/Read me.md"]);
});

test("a long text without spaces is searched quickly", () => {
  const started = performance.now();
  placesIn("a/b.c".repeat(100_000), ROOT);
  placesIn("a.".repeat(100_000), ROOT);
  filesNamed("`".repeat(200_000), ROOT);
  expect(performance.now() - started).toBeLessThan(1500);
});
