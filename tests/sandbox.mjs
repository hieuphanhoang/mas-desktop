// Runs installed.mjs on a clean Windows: in Windows Sandbox, which starts empty and forgets everything.
//
//   node tests/sandbox.mjs <older test setup.exe> <newer test setup.exe> [real setup.exe]
//   node tests/sandbox.mjs --kit-only <older> <newer>      (runs the same kit here, to test the kit itself)
//
// The sandbox gets a read-only folder with the installers and the test's own Node and Python. Neither is
// on its PATH or installed. With a real setup.exe it also takes a picture of what Windows says when somebody
// opens that file after a download. Results are in work/sandbox/results.
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { APP, PYTHON, sleep } from "./app.mjs";

const args = process.argv.slice(2), here = args[0] === "--kit-only";
const [older, newer, real] = (here ? args.slice(1) : args).map((file) => path.resolve(file));
const WORK = path.join(APP, "work/sandbox"), KIT = path.join(WORK, "kit"), RESULTS = path.join(WORK, "results");
const SANDBOX = path.join(process.env.SystemRoot, "System32/WindowsSandbox.exe");
if (!here) assert.ok(fs.existsSync(SANDBOX), "Windows Sandbox is not turned on, or Windows needs a restart first");

fs.rmSync(WORK, { recursive: true, force: true, maxRetries: 10 });
fs.mkdirSync(path.join(KIT, "setup"), { recursive: true });
fs.mkdirSync(RESULTS);
fs.mkdirSync(path.join(KIT, "tools"));
fs.copyFileSync(process.execPath, path.join(KIT, "tools/node.exe")); // not in the current folder of the test, where Windows would find it
for (const name of ["app.mjs", "installed.mjs", "dialog.py", "make_project.py", "processes.py"]) {
  fs.mkdirSync(path.join(KIT, "tests"), { recursive: true });
  fs.copyFileSync(path.join(import.meta.dirname, name), path.join(KIT, "tests", name));
}
fs.cpSync(path.join(APP, "node_modules/playwright-core"), path.join(KIT, "node_modules/playwright-core"), { recursive: true });
// app.mjs looks for Python where a checkout of MAS has it. Here that is a whole Python, not a venv.
const ask = (code) => execFileSync(PYTHON, ["-c", code], { encoding: "utf8" }).trim();
const python = path.join(KIT, "engine/backend/.venv/Scripts");
fs.cpSync(ask("import sys; print(sys.base_prefix)"), python, { recursive: true, dereference: true, filter: (file) => !/[\\/](__pycache__|test|tcl|include|EXTERNALLY-MANAGED)$/.test(file) });
fs.cpSync(ask("import psutil, os; print(os.path.dirname(psutil.__file__))"), path.join(python, "Lib/site-packages/psutil"), { recursive: true });
const inKit = (file) => {
  for (const one of [file, file.replace(/\.exe$/, ".json")]) if (fs.existsSync(one)) fs.copyFileSync(one, path.join(KIT, "setup", path.basename(one)));
  return "setup\\" + path.basename(file);
};
const test = `tests\\installed.mjs ${inKit(older)} ${inKit(newer)}`;

if (here) {
  const child = spawn(path.join(KIT, "tools/node.exe"), test.split(" "), { cwd: KIT, stdio: "inherit", env: { ...process.env, MAS_DESKTOP_ENGINE: path.join(KIT, "engine") } });
  process.exit(await new Promise((resolve) => child.once("exit", resolve)));
}

// %1 is the folder for results. Files are copied first: a test must be able to write, and the real drive is faster.
fs.writeFileSync(path.join(KIT, "run.cmd"), `@echo off
set R=C:\\results
ver > %R%\\windows.txt
(for %%p in (python py node npm uv git claude codex) do @where %%p 2>nul) > %R%\\programs.txt
dir /b C:\\Windows\\System32\\vcruntime140*.dll C:\\Windows\\System32\\msvcp140*.dll > %R%\\vcruntime.txt 2>&1
robocopy C:\\kit-ro C:\\kit /E /NFL /NDL /NJH /NJS /NP > nul
cd /d C:\\kit
set MAS_DESKTOP_ENGINE=C:\\kit\\engine
tools\\node.exe ${test} > %R%\\log.txt 2>&1
set CODE=%ERRORLEVEL%
${real ? `powershell -NoProfile -ExecutionPolicy Bypass -File C:\\kit\\look.ps1 "C:\\kit\\${inKit(real)}" > %R%\\look.txt 2>&1` : "rem"}
> %R%\\exit.txt echo %CODE%
shutdown /s /t 0
`.replaceAll("\n", "\r\n"));
fs.writeFileSync(path.join(KIT, "look.ps1"), `param([string]$File)
# What a browser writes next to a downloaded file.
Set-Content -LiteralPath $File -Stream Zone.Identifier -Value "[ZoneTransfer]", "ZoneId=3", "HostUrl=https://example.com/"
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
function Save-Screen([string]$Name) {
  $b = [Windows.Forms.Screen]::PrimaryScreen.Bounds
  $i = New-Object Drawing.Bitmap $b.Width, $b.Height
  [Drawing.Graphics]::FromImage($i).CopyFromScreen($b.Location, [Drawing.Point]::Empty, $b.Size)
  $i.Save("C:\\results\\$Name.png")
}
Start-Process explorer.exe -ArgumentList ('"' + $File + '"')
Start-Sleep 12; Save-Screen "opened-12s"
Start-Sleep 25; Save-Screen "opened-37s"
Get-Process | Where-Object MainWindowTitle | Select-Object Name, MainWindowTitle | Format-Table -AutoSize
"installed: " + (Test-Path "$env:LOCALAPPDATA\\Programs\\mas-desktop\\MAS Desktop.exe")
`.replaceAll("\n", "\r\n"));
const folder = (host, inside, readOnly) => `<MappedFolder><HostFolder>${host}</HostFolder><SandboxFolder>${inside}</SandboxFolder><ReadOnly>${readOnly}</ReadOnly></MappedFolder>`;
const config = path.join(WORK, "clean-windows.wsb");
fs.writeFileSync(config, `<Configuration>
  <MemoryInMB>8192</MemoryInMB><AudioInput>Disable</AudioInput><VideoInput>Disable</VideoInput><ClipboardRedirection>Disable</ClipboardRedirection><PrinterRedirection>Disable</PrinterRedirection>
  <MappedFolders>${folder(KIT, "C:\\kit-ro", true)}${folder(RESULTS, "C:\\results", false)}</MappedFolders>
  <LogonCommand><Command>C:\\kit-ro\\run.cmd</Command></LogonCommand>
</Configuration>
`);
spawn(SANDBOX, [config], { stdio: "ignore", detached: true }).unref();
const read = (name) => { try { return fs.readFileSync(path.join(RESULTS, name), "utf8"); } catch { return ""; } };
let printed = 0;
for (const end = Date.now() + 15 * 60_000; !read("exit.txt"); await sleep(1000)) {
  const log = read("log.txt");
  process.stdout.write(log.slice(printed));
  printed = log.length;
  if (Date.now() > end) { console.error("no result after 15 minutes; the sandbox is still open"); process.exit(1); }
}
console.log(read("log.txt").slice(printed));
console.log(`Windows: ${read("windows.txt").trim()}\nprograms found on its PATH: ${read("programs.txt").trim() || "none"}\nC++ runtime in Windows: ${read("vcruntime.txt").trim() || "none"}\n${read("look.txt")}`);
process.exitCode = Number(read("exit.txt"));
