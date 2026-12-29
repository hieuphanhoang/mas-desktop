import type { ScheduledRun } from "../api/types";
import { changedParts, rhythm, runText, when } from "./schedules";

const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
const other = zone === "Pacific/Kiritimati" ? "Pacific/Pago_Pago" : "Pacific/Kiritimati"; // 14 hours before UTC: nowhere else it is as late
const run = (over: Partial<ScheduledRun>): ScheduledRun => ({ planned_at: "2027-01-04T02:00:00Z", at: "2027-01-04T02:00:01Z", state: "sent", reason: null, missed_count: 0, delivery: null, ...over });

test("when a schedule runs", () => {
  expect(rhythm({ weekday: null, local_time: "09:00" })).toBe("Every day at 09:00");
  expect(rhythm({ weekday: 1, local_time: "17:30" })).toBe("Every Monday at 17:30");
  expect(rhythm({ weekday: 7, local_time: "00:05" })).toBe("Every Sunday at 00:05");
});

test("a time is shown as the project has it, and as this computer has it where that differs", () => {
  const here = when("2027-01-04T02:00:00Z", zone);
  expect(here).toMatch(/^\w{3},? \d{1,2} Jan 2027, \d\d:\d\d$/);
  expect(when("2027-01-04T02:00:00Z", "Pacific/Kiritimati")).toMatch(other === "Pacific/Kiritimati" ? /^Mon,? 4 Jan 2027, 16:00 in Pacific\/Kiritimati \(.+ on this computer\)$/ : /16:00$/);
  expect(when("2027-01-04T02:00:00Z", "Not/AZone")).toBe(`${here} on this computer`);
});

test("what changed since the owner enabled it", () => {
  expect(changedParts(["notes"])).toBe("the notes");
  expect(changedParts(["lead", "model", "connection"])).toBe("the lead, a model and a connection");
  expect(changedParts([])).toBe("the setup");
});

test("what became of a planned time", () => {
  const at = when("2027-01-04T02:00:00Z", zone);
  expect(runText(run({}), zone)).toBe(at);
  expect(runText(run({ planned_at: null }), zone)).toBe(`started by you on ${at}`);
  expect(runText(run({ state: "skipped" }), zone)).toBe(`${at}, not sent because the request before it still waits`);
  expect(runText(run({ state: "missed", missed_count: 1 }), zone)).toBe(`${at}, missed because MAS was closed or the computer slept`);
  expect(runText(run({ state: "missed", missed_count: 3 }), zone)).toBe(`${at}, missed because MAS was closed or the computer slept. 3 planned times passed`);
  expect(runText(run({ state: "not_sent", reason: "no_lead" }), zone)).toBe(`${at}, not sent. This project has no lead that can get requests.`);
});
