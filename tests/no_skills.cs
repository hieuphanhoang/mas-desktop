// A stand-in codex.exe for tests/live-skill.mjs. It starts the real Codex as on a PC without the Owner's skills.
// The file codex.txt next to it holds the path of the real codex.exe and, on the second line, the options to add.
using System;
using System.Diagnostics;
using System.IO;
using System.Text.RegularExpressions;

static class NoSkills
{
    static int Main()
    {
        string[] lines = File.ReadAllLines(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "codex.txt"));
        string given = Regex.Replace(Environment.CommandLine, "^\\s*(\"[^\"]*\"|\\S+)\\s*", "");
        // Input and output are inherited, so nothing is read or changed on the way.
        using (Process real = Process.Start(new ProcessStartInfo(lines[0], lines[1] + " " + given) { UseShellExecute = false }))
        {
            real.WaitForExit();
            return real.ExitCode;
        }
    }
}
