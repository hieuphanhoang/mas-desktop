import { reasonText } from "./reasons";

test.each([
  ["login_unclear: Claude would use an API key instead of your subscription. Nothing was sent.", "Claude would use an API key instead of your subscription. Nothing was sent."],
  ["key_missing: The key of \"Work\" is gone.\nEnter it again.", "The key of \"Work\" is gone.\nEnter it again."],
  ["missing_reply", "The run ended without an answer in the thread."],
  ["thread_unavailable", "Thread unavailable."],
  ["constructor", "Constructor."],
  ["Owner terminal open", "Owner terminal open"],
  ["Connection changed. The next run starts a new session.", "Connection changed. The next run starts a new session."],
  ["3 calls: two are waiting", "3 calls: two are waiting"],
  [null, null], [undefined, null], ["", null],
])("%j reads as %j", (reason, text) => expect(reasonText(reason)).toBe(text));
