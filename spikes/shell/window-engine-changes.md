# Window + engine: what changed since the previous run

- "both crash together": fail -> pass. The engine was already gone in the first run; the check listed Electron's own helper processes too early. It now waits up to 10 s for an empty list.
- "engine launcher killed": now also checks that nothing is left after the window is closed.
- All other cases: same result.
