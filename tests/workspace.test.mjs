// The Workspace in the real app: open a C project, read it, edit it, and never lose somebody else's change.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe } from "node:test";
import { it, readJson, startRun, team, until, withProject } from "./app.mjs";

const SLOW = JSON.stringify(["--fake-adapter", "--fake-delay", "1.5"]); // a run takes about 6 s
const EDIT = "/* edited */";

/** Another program writes the file the way most editors and agents do: a new file takes the name. */
function writeAsOther(file, text) {
  fs.writeFileSync(file + ".other", text);
  for (let tries = 0; ; tries++) {
    try { return fs.renameSync(file + ".other", file); } catch (error) { if (tries > 50) throw error; }
  }
}

const lines = (text) => text.replaceAll("\r\n", "\n");

describe("workspace", { concurrency: 5 }, () => {
  it("C projects are opened, read and searched, and are still open after a restart", async ({ folder, app }) => {
    const { one, ui, root } = await withProject(folder, app);
    const { page } = one;
    assert.deepEqual(await ui.rows(), ["Lamp board é", "docs", "include", "legacy", "src", "firmware.bin"]);
    assert.deepEqual(fs.readdirSync(root).sort(), [".git", "build", "docs", "firmware.bin", "include", "legacy", "node_modules", "src"]); // nothing was added
    await page.getByLabel("Show hidden").check();
    await ui.row("build").waitFor();
    await page.getByLabel("Show hidden").uncheck();

    await ui.row("src").click();
    await ui.row("main.c").click();
    await ui.tab("main.c").waitFor();
    const main = lines(fs.readFileSync(path.join(root, "src/main.c"), "utf8"));
    await until("the text", async () => (await ui.text.innerText()).startsWith("/* main.c - blink"));
    assert.equal((await ui.text.locator(".cm-line").allTextContents()).join("\n"), main);
    assert.deepEqual((await ui.panel.locator(".cm-lineNumbers .cm-gutterElement").allTextContents()).slice(1, 4), ["1", "2", "3"]);
    const colour = (text) => ui.text.getByText(text, { exact: true }).first().evaluate((e) => getComputedStyle(e).color);
    assert.equal(new Set([await colour("/* main.c - blink a lamp and report over the serial port */"), await colour("#include"), await colour("static"), await colour("BLINK_MS")]).size, 4);
    assert.match(await ui.status.innerText(), /UTF-8[\s\S]*CRLF line endings/);

    await page.keyboard.press("Control+f"); // search in the file
    await page.keyboard.type("ticks");
    await until("the found words", async () => (await ui.panel.locator(".cm-searchMatch").count()) === 4);
    await page.keyboard.press("Escape");

    await ui.open("uart.h");
    await ui.open("large.c");
    await until("the large file", async () => (await ui.text.innerText()).includes("table_000000"));
    await ui.open("too_large.c");
    await ui.panel.getByText("larger than 5 MiB. The Workspace does not open").waitFor();
    await ui.open("firmware.bin");
    await ui.panel.getByText("This is a binary file, so there is no text to show.").waitFor();

    // A second folder, with a file of the same name.
    const second = path.join(folder, "Second board");
    fs.cpSync(path.join(root, "src"), path.join(second, "src"), { recursive: true });
    fs.writeFileSync(path.join(one.data, "folders.json"), JSON.stringify([second]));
    await page.getByRole("button", { name: "Open folder", exact: true }).click();
    await ui.row("Second board").waitFor();
    await page.keyboard.press("Control+p");
    await page.getByRole("combobox", { name: "File name" }).fill("main.c");
    await page.getByRole("dialog").getByRole("option", { name: /Second board/ }).click();
    const all = ["main.cLamp board é/src", "uart.h", "large.c", "too_large.c", "firmware.bin", "main.cSecond board/src"];
    await until("the second main.c", async () => (await page.getByRole("tab").allTextContents()).join() === all.join());

    one.command("close");
    assert.equal(await one.ended(), 0);
    const again = await app().start();
    await until("the same tabs", async () => (await again.page.getByRole("tab").allTextContents()).join() === all.join());
    await again.page.getByRole("treeitem", { name: "Second board" }).waitFor();
    await again.page.getByRole("treeitem", { name: "main.c" }).waitFor();
    again.command("close");
    assert.equal(await again.ended(), 0);
  });

  it("a save changes the edited line only, in every encoding", async ({ folder, app }) => {
    const { one, ui, root, files } = await withProject(folder, app);
    const shown = { ascii: "UTF-8", "utf-8": "UTF-8", "utf-16-le": "UTF-16 LE", gb18030: "Chinese, simplified (GB18030)", cp932: "Japanese (Shift_JIS)", cp949: "Korean (EUC-KR)", cp1252: "Western European (Windows-1252)" };
    for (const [name, [codec, ending]] of Object.entries(files)) {
      if (/^(build|node_modules|\.git)/.test(name)) continue;
      const file = path.join(root, name), before = fs.readFileSync(file);
      await ui.open(name);
      if (name.endsWith(".md")) await ui.button("Source").click();
      const keep = ui.button(`Keep ${shown[codec]}`);
      if (/^cp|gb/.test(codec)) { // only ever a guess, so the Owner confirms it
        assert.match(await ui.status.innerText(), /a guess/, name);
        await keep.click();
        await keep.waitFor({ state: "detached" });
      }
      await ui.typeFirstLine(EDIT);
      await ui.save(path.posix.basename(name));
      const bom = [Buffer.from([0xef, 0xbb, 0xbf]), Buffer.from([0xff, 0xfe])].find((b) => before.subarray(0, b.length).equals(b)) ?? Buffer.alloc(0);
      const added = Buffer.from(EDIT + (ending === "crlf" ? "\r\n" : "\n"), codec === "utf-16-le" ? "utf16le" : "ascii");
      assert.deepEqual(fs.readFileSync(file), Buffer.concat([bom, added, before.subarray(bom.length)]), name);
    }

    // Mixed line endings: a new line gets the usual one, the others stay.
    await ui.open("mixed.c");
    await ui.typeFirstLine(EDIT);
    await ui.save("mixed.c");
    assert.equal(fs.readFileSync(path.join(root, "legacy/mixed.c"), "latin1"), `${EDIT}\r\nint a;\r\nint b;\nint c;\r\n`);

    // A character the file cannot hold is refused, and nothing is written.
    const western = path.join(root, "legacy/western.c"), before = fs.readFileSync(western);
    await ui.open("western.c");
    await ui.typeFirstLine("// 온도");
    await one.page.keyboard.press("Control+s");
    await ui.panel.getByText(/Not saved: Western European \(Windows-1252\) has no code for some characters/).waitFor();
    await ui.button("Line 1, column 4").waitFor();
    assert.deepEqual(fs.readFileSync(western), before);
    assert.deepEqual(fs.readdirSync(path.join(root, "legacy")).filter((f) => f.startsWith(".")), []);

    await one.page.keyboard.press("Control+z");
    await one.page.keyboard.press("Control+z");
    await ui.tab("western.c").waitFor();
    one.command("close");
    assert.equal(await one.ended(), 0);
  });

  it("a save never overwrites a change made in the meantime", async ({ folder, app }) => {
    const { one, ui, root } = await withProject(folder, app);
    const file = path.join(root, "src/main.c"), original = fs.readFileSync(file, "utf8");
    const read = () => fs.readFileSync(file, "utf8");
    const compare = one.page.getByRole("region", { name: "Compare versions" });
    await ui.open("main.c");

    // The agent changes the file while the Owner types, and the Owner saves.
    const theirs = original.replace("115200", "921600");
    await ui.typeFirstLine("// mine");
    writeAsOther(file, theirs);
    await one.page.keyboard.press("Control+s");
    await compare.waitFor();
    assert.equal(read(), theirs);
    assert.match(await compare.innerText(), /921600[\s\S]*\/\/ mine/);
    assert.equal(await ui.button("Save").isEnabled(), false);

    // Copy the agent's change into the own version, then save that.
    await compare.getByRole("button", { name: "Copy this change into your version" }).last().click();
    await compare.getByRole("button", { name: "Save my version over it" }).click();
    await ui.tab("main.c").waitFor();
    assert.equal(read(), "// mine\r\n" + theirs);

    // The file changes again before the choice: the choice was for another version, so it is asked again.
    await ui.typeFirstLine("// second");
    writeAsOther(file, theirs + "// a\r\n");
    await one.page.keyboard.press("Control+s");
    await compare.getByText("// a", { exact: true }).first().waitFor();
    writeAsOther(file, theirs + "// b\r\n");
    await compare.getByRole("button", { name: "Save my version over it" }).click();
    await compare.getByText("// b", { exact: true }).first().waitFor();
    assert.equal(read(), theirs + "// b\r\n");
    await compare.getByRole("button", { name: "Take the version on disk" }).click();
    await ui.tab("main.c").waitFor();
    assert.equal(await one.page.evaluate(() => document.querySelector(".file--on .cm-content").innerText.includes("921600")), true);

    // After a save, a later change by somebody else shows up by itself.
    await ui.typeFirstLine("// third");
    await ui.save("main.c");
    writeAsOther(file, original);
    await ui.tab("main.c, changed on disk").waitFor({ timeout: 8_000 });
    await ui.button("Reload").click();
    await ui.tab("main.c").waitFor();
    fs.rmSync(file);
    await ui.panel.getByText("This file is no longer on disk").waitFor({ timeout: 8_000 });
    assert.equal(fs.existsSync(file), false);
    one.command("close");
    assert.equal(await one.ended(), 0);
  });

  it("a working agent is announced, and protected files cannot be edited", async ({ folder, app }) => {
    const { one, ui, root } = await withProject(folder, app, { MAS_DESKTOP_ENGINE_ARGS: SLOW }, async (one, root) => {
      const made = await team(one, root);
      await startRun(one, made);
      return made;
    });
    await ui.open("main.c");
    await until("the warning", async () => /is running and could change this file/.test(await ui.status.innerText()));
    await until("the end of the run", async () => !/is running/.test(await ui.status.innerText()), 25_000);

    // The agents' log is not edited here, and Git data is not even opened.
    const log = path.join(root, ".handoff/INDEX.md"), before = fs.readFileSync(log);
    await ui.open("INDEX.md");
    await until("the reason", async () => /Read-only: .*agent logs/.test(await ui.status.innerText()));
    await ui.button("Source").click();
    await ui.text.click();
    await one.page.keyboard.type("x");
    assert.equal(await ui.button("Save").count(), 0);
    await one.page.keyboard.press("Control+s");
    await ui.tab("INDEX.md").waitFor();
    assert.deepEqual(fs.readFileSync(log), before);
    await one.page.getByLabel("Show hidden").check();
    await ui.row(".git").click();
    assert.equal(await ui.row("config").count(), 0);
    one.command("close");
    assert.equal(await one.ended(), 0);
  });

  it("unsaved text survives a quit that is taken back and a crash of the engine", async ({ folder, app }) => {
    const { one, ui, root } = await withProject(folder, app);
    const file = path.join(root, "src/uart.c"), original = fs.readFileSync(file, "utf8");
    await ui.open("uart.c");
    await ui.typeFirstLine("// kept");
    await one.page.getByRole("link", { name: "Projects" }).first().click(); // another page and back
    await one.page.getByRole("link", { name: "Workspace" }).first().click();
    await ui.tab("uart.c, unsaved").waitFor();

    one.answer(["not saved", "Go back"]);
    one.command("close");
    await until("the question", () => one.log().some((e) => e.event === "answer" && e.answer === "back"));

    one.answer(["stopped unexpectedly", "Start it again"], ["not saved", "Go back"]);
    process.kill(readJson(path.join(one.data, "state/instance.json")).pid);
    await until("a new engine", () => one.log().filter((e) => e.event === "engine" && e.ok).length === 2);
    assert.match(await ui.text.innerText(), /^\/\/ kept/);
    await until("the save", async () => {
      await one.page.keyboard.press("Control+s");
      return fs.readFileSync(file, "utf8") === "// kept\n" + original;
    });
    await ui.tab("uart.c").waitFor();

    // Closing the tab asks in the app itself.
    await ui.typeFirstLine("// dropped");
    await one.page.getByRole("button", { name: "Close uart.c" }).click();
    const ask = one.page.getByRole("dialog", { name: "Save your changes to uart.c?" });
    await ask.getByRole("button", { name: "Discard" }).click();
    await ui.tab("uart.c, unsaved").waitFor({ state: "detached" });
    one.command("close");
    assert.equal(await one.ended(), 0);
    assert.equal(fs.readFileSync(file, "utf8"), "// kept\n" + original);
  });

  it("Markdown shows as a page, without foreign code or pictures", async ({ folder, app }) => {
    const { one, ui } = await withProject(folder, app);
    const { page } = one;
    await ui.open("README.md");
    const view = page.getByRole("region", { name: "Preview" });
    await view.getByRole("heading", { name: "Lamp board" }).waitFor();
    assert.equal(await view.getByRole("cell", { name: "PA5" }).count(), 1);
    assert.deepEqual(await view.getByRole("checkbox").evaluateAll((all) => all.map((c) => c.checked)), [true, false]);
    assert.match(await view.locator("pre").first().innerText(), /int main\(void\);/);
    await until("the picture", () => view.locator("img").evaluateAll((all) => all.some((i) => i.naturalWidth === 40)));
    assert.deepEqual(await view.locator("img").evaluateAll((all) => all.filter((i) => !i.src.startsWith(location.origin)).length), 0);
    assert.equal(await page.evaluate(() => window.hacked), undefined);
    assert.equal(await view.getByText("Embedded HTML not shown").count(), 2);

    await view.getByRole("link", { name: "the maker" }).click();
    await until("the browser", () => one.stub("open-external").length === 1);
    assert.equal(one.stub("open-external")[0].url, "https://example.com/board");

    await ui.button("Side by side").click();
    await ui.text.click();
    await page.keyboard.press("Control+Home");
    await page.keyboard.type("# New title\n\n");
    await view.getByRole("heading", { name: "New title" }).waitFor();
    await ui.save("README.md");
    await view.getByRole("link", { name: "main.c" }).click();
    await ui.tab("main.c").waitFor();
    one.command("close");
    assert.equal(await one.ended(), 0);
  });
});
