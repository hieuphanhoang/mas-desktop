import { copyText } from "./copyText";

const command = vi.fn();
beforeEach(() => {
  command.mockReset();
  Object.defineProperty(document, "execCommand", { configurable: true, value: command });
});
afterEach(() => {
  Reflect.deleteProperty(navigator, "clipboard");
  Reflect.deleteProperty(document, "execCommand");
  document.body.replaceChildren();
});

const clipboard = (writeText: (text: string) => Promise<void>) => Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });

test("uses the clipboard of the browser when it is allowed", async () => {
  const writeText = vi.fn(async () => {});
  clipboard(writeText);
  expect(await copyText("a")).toBe(true);
  expect(writeText).toHaveBeenCalledWith("a");
  expect(command).not.toHaveBeenCalled();
});

test("copies with the browser's own command when the clipboard is refused", async () => {
  clipboard(async () => { throw new DOMException("denied", "NotAllowedError"); });
  const button = document.body.appendChild(document.createElement("button"));
  button.focus();
  let selected = "";
  command.mockImplementation(() => {
    const box = document.activeElement as HTMLTextAreaElement;
    selected = box.value.slice(box.selectionStart, box.selectionEnd);
    return true;
  });
  expect(await copyText("line 1\nline 2 é")).toBe(true);
  expect(command).toHaveBeenCalledWith("copy");
  expect(selected).toBe("line 1\nline 2 é");
  expect(document.querySelector("textarea")).toBeNull();
  expect(document.activeElement).toBe(button);
});

test("says so when nothing could be copied", async () => {
  command.mockReturnValue(false);
  expect(await copyText("a")).toBe(false);
});
