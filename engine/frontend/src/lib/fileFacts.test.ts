import type { FileWriter } from "../api/types";
import { baseName, dirName, fileSize, isCFile, isMarkdown, writerWarnings } from "./fileFacts";
import { indentOf } from "./editor";

const writer = (agent_name: string, state: FileWriter["state"]): FileWriter => ({ project_id: "p", agent_id: agent_name.toLowerCase(), agent_name, state });

test("who could change the file is said in one sentence per kind", () => {
  expect(writerWarnings([])).toEqual([]);
  expect(writerWarnings([writer("Fable", "running")])).toEqual(["Fable is running and could change this file."]);
  expect(writerWarnings([writer("Fable", "running"), writer("Max", "running"), writer("Ada", "running")])).toEqual(["Fable, Max and Ada are running and could change this file."]);
  expect(writerWarnings([writer("Max", "unknown"), writer("Fable", "terminal"), writer("Fable", "terminal")])).toEqual([
    "Max may still be running and could change this file.",
    "The open terminal of Fable could change this file.",
  ]);
});

test("sizes, names and kinds", () => {
  expect([0, 1, 1023, 1024, 5 * 1024 * 1024].map(fileSize)).toEqual(["0 bytes", "1 byte", "1023 bytes", "1.0 KiB", "5.0 MiB"]);
  expect(["src/main.c", "main.c", "D:/work/fw/", "D:/", "/"].map(baseName)).toEqual(["main.c", "main.c", "fw", "D:/", "/"]);
  expect(["src/drv/main.c", "main.c"].map(dirName)).toEqual(["src/drv", ""]);
  for (const p of ["a.c", "b/A.H", "x.cc", "x.cpp", "x.cxx", "x.hh", "x.hpp", "x.hxx", "x.inl", "x.ino"]) expect(isCFile(p)).toBe(true);
  for (const p of ["c", "a.cs", "a.c.txt", "main.py", "a.css"]) expect(isCFile(p)).toBe(false);
  expect(["README.md", "a.MARKDOWN", "a.mdx", "md"].map(isMarkdown)).toEqual([true, true, false, false]);
});

test("the Tab key indents as the file does", () => {
  expect(indentOf("")).toBe("    ");
  expect(indentOf("int a;\nint b;\n")).toBe("    ");
  expect(indentOf("a\n\tb\n\t\tc\n")).toBe("\t");
  expect(indentOf("a\n  b\n    c\n  d\n")).toBe("  ");
  expect(indentOf("a\n    b\n        c\n    d\n")).toBe("    ");
  // the stars of a comment block are not an indentation of their own
  expect(indentOf("/*\n * a\n * b\n */\nint f(void)\n{\n    return 1;\n}\n")).toBe("    ");
});
