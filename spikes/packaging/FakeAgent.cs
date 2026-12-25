// Stand-in for the Claude CLI: a small native program, so the test never lends Python to the bundle.
// It answers the engine's --version/--help probe, speaks the stream-json protocol, and does what a real agent
// is told to do in a run: "lead" rings another member with `mas call`, "helper" replies in the thread.
// No model and no network are used. Built by run_test.py with the C# compiler that is part of Windows.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;

static class FakeAgent
{
    static readonly UTF8Encoding Utf8 = new UTF8Encoding(false);
    static string session = "11111111-1111-4111-8111-111111111111";

    static string Json(string value)
    {
        var text = new StringBuilder("\"");
        foreach (char c in value)
        {
            if (c == '"' || c == '\\') text.Append('\\').Append(c);
            else if (c < 32) text.AppendFormat("\\u{0:x4}", (int)c);
            else text.Append(c);
        }
        return text.Append('"').ToString();
    }

    static void Emit(string line)
    {
        byte[] raw = Utf8.GetBytes(line + "\n");
        using (var stream = Console.OpenStandardOutput()) { stream.Write(raw, 0, raw.Length); stream.Flush(); }
    }

    static string Env(string name) { return Environment.GetEnvironmentVariable(name) ?? ""; }

    // Runs a program the way an agent's shell tool does and records exit code and output.
    static int Step(List<string> record, string label, string file, string arguments, Dictionary<string, string> extra)
    {
        var start = new ProcessStartInfo(file, arguments) {
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Utf8, StandardErrorEncoding = Utf8 };
        if (extra != null) foreach (var pair in extra) start.EnvironmentVariables[pair.Key] = pair.Value;
        var output = new StringBuilder();
        int code = -1;
        try
        {
            using (var process = new Process { StartInfo = start })
            {
                process.OutputDataReceived += (s, e) => { if (e.Data != null) lock (output) output.AppendLine(e.Data); };
                process.ErrorDataReceived += (s, e) => { if (e.Data != null) lock (output) output.AppendLine(e.Data); };
                process.Start();
                process.BeginOutputReadLine();
                process.BeginErrorReadLine();
                if (!process.WaitForExit(30000)) { process.Kill(); output.AppendLine("(timed out)"); }
                process.WaitForExit();
                code = process.ExitCode;
            }
        }
        catch (Exception error) { output.AppendLine(error.Message); }
        string text = output.ToString().Trim();
        string secret = Env("MAS_AGENT_TOKEN");
        if (secret.Length > 0) text = text.Replace(secret, "[redacted]");
        record.Add("{\"agent\":" + Json(Env("MAS_AGENT_ID")) + ",\"step\":" + Json(label) + ",\"exit\":" + code + ",\"output\":" + Json(text) + "}");
        return code;
    }

    // The command the engine's prompt gives to agents.
    static int Write(List<string> record, string label, string arguments, string body, Dictionary<string, string> extra)
    {
        string file = Path.Combine(Path.GetTempPath(), "body-" + Guid.NewGuid().ToString("N") + ".md");
        File.WriteAllText(file, body, Utf8);
        int code = Step(record, label, Env("COMSPEC"), "/d /s /c \"uv run --no-project .handoff/handoff.py " + arguments + " --body-file \"" + file + "\"\"", extra);
        File.Delete(file);
        return code;
    }

    static bool HelperReplied(string thread)
    {
        try
        {
            foreach (string file in Directory.GetFiles(".handoff\\threads", thread + "-*.md"))
                if (File.ReadAllText(file, Utf8).Contains("**[Helper,")) return true;
        }
        catch (IOException) { }
        return false;
    }

    static int Main(string[] args)
    {
        string line = string.Join(" ", args);
        if (line.Contains("--version")) { Emit("fake-agent 1.0"); return 0; }
        if (line.Contains("--help"))
        {
            Emit("--session-id --resume --output-format --permission-prompts --name");
            return 0;
        }
        for (int i = 0; i + 1 < args.Length; i++)
            if (args[i] == "--session-id" || args[i] == "--resume") session = args[i + 1];
        string prompt = new StreamReader(Console.OpenStandardInput(), Utf8).ReadToEnd();
        Emit("{\"type\":\"system\",\"subtype\":\"init\",\"session_id\":" + Json(session) + "}");

        string thread = Regex.Match(prompt, "\"thread_id\": \"((?:AGENT|ASK)-\\d+)\"").Groups[1].Value;
        string who = Env("MAS_AGENT_ID"), cmd = Env("COMSPEC");
        var record = new List<string>();
        bool good = true;
        foreach (string tool in new[] { "mas", "uv", "python", "py", "node", "git" })
            Step(record, "where " + tool, cmd, "/d /c chcp 65001>nul & where " + tool, null);
        const string which = "uv run --no-project python -c \"import sys; print(sys.version.split()[0], sys.executable)\"";
        // This PC has a registered Python; a clean PC does not. "only-managed" hides the registered one.
        var clean = new Dictionary<string, string> { { "UV_PYTHON_PREFERENCE", "only-managed" }, { "UV_PYTHON_DOWNLOADS", "never" } };
        // What the engine would have to pass on: the bundled Python, next to the Scripts folder on the agent's PATH.
        var ready = new Dictionary<string, string>(clean);
        foreach (string folder in Env("PATH").Split(';'))
            if (!ready.ContainsKey("UV_PYTHON") && File.Exists(Path.Combine(folder, "mas.exe")))
                ready["UV_PYTHON"] = Path.GetFullPath(Path.Combine(folder, "..\\python.exe"));
        if (who == "lead")
        {
            string call = "mas call helper --thread " + thread + " --note \"please reply\"";
            good = Step(record, "mas call (cmd)", cmd, "/d /c " + call, null) == 0;
            // Same call, same idempotency key: must return the same delivery, not a second one.
            string shell = Path.Combine(Env("SYSTEMROOT"), "System32\\WindowsPowerShell\\v1.0\\powershell.exe");
            good &= Step(record, "mas call again (PowerShell)", shell, "-NoProfile -Command \"" + call.Replace("\"", "'") + "\"", null) == 0;
            good &= Write(record, "agent asks the Owner", "new \"Which colour?\" --ask --frm Lead --to Owner --type QUESTION", "Which colour should it be?\n", ready) == 0;
            for (int i = 0; i < 300 && !HelperReplied(thread); i++) System.Threading.Thread.Sleep(100);
            good &= Write(record, "lead replies last", "reply " + thread + " --frm Lead --status answered", "The helper has answered.\n", ready) == 0;
        }
        else
        {
            Step(record, "agent uv, as the engine starts it on this PC", cmd, "/d /c " + which, null);
            Step(record, "agent uv, no Python registered (clean PC)", cmd, "/d /c " + which, clean);
            string arguments = "reply " + thread + " --frm Helper --status answered", body = "Reply written by the helper through uv.\n";
            if (Write(record, "agent reply, no Python registered (clean PC)", arguments, body, clean) != 0)
                good = Write(record, "agent reply, with UV_PYTHON = the bundled Python", arguments, body, ready) == 0;
        }
        string log = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "agent-record.jsonl");
        File.AppendAllText(log, string.Join("\n", record) + "\n", Utf8);
        Emit("{\"type\":\"assistant\",\"session_id\":" + Json(session) + ",\"message\":{\"content\":[{\"type\":\"text\",\"text\":\"done\"}]}}");
        Emit("{\"type\":\"result\",\"session_id\":" + Json(session) + ",\"subtype\":" + (good ? "\"success\"" : "\"error_during_execution\"") + ",\"is_error\":" + (good ? "false" : "true") + "}");
        return good ? 0 : 1;
    }
}
