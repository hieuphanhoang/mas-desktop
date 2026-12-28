import { useEffect, useRef, useSyncExternalStore } from "react";
import { fileKey, folderKey } from "../../api/types";
import { baseName, dirName } from "../../lib/fileFacts";
import { fileOf, isChanged, isGone, type FileSnapshot } from "../../lib/openFile";
import { showTab, type OpenTab } from "../../lib/workspace";
import { Icon } from "../icons";

// No spaces: other elements refer to these ids.
export const tabId = (key: string) => `tab-${encodeURIComponent(key)}`;
export const panelId = (key: string) => `file-${encodeURIComponent(key)}`;

/** The lamp of a tab: dark while the text is what is on disk. The words are part of the tab's name. */
export function lampOf(s: FileSnapshot): { tone: "off" | "unsaved" | "changed" | "both"; words: string } {
  const disk = isGone(s) ? "no longer on disk" : isChanged(s) ? "changed on disk" : "";
  if (!s.dirty) return disk ? { tone: "changed", words: disk } : { tone: "off", words: "" };
  return disk ? { tone: "both", words: `unsaved, ${disk}` } : { tone: "unsaved", words: "unsaved" };
}

/** The open files. Arrow keys move between them, Delete or a middle click closes one. */
export function FileTabs({ tabs, active, names, onClose, onMenu }: {
  tabs: OpenTab[];
  active: string | null;
  names: Map<string, string>;
  onClose: (key: string) => void;
  /** A right click, or the menu key, on a tab. */
  onMenu: (tab: OpenTab, x: number, y: number) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const bases = tabs.map((t) => baseName(t.path));
  // Closing the tab that has the focus, also through the question about unsaved edits, must not lose the focus.
  const focused = useRef(false);
  useEffect(() => {
    const tab = box.current?.querySelector<HTMLElement>("[aria-selected=true]");
    tab?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
    if (focused.current && document.activeElement === document.body) tab?.focus();
  }, [active, tabs.length]);

  const key = (e: React.KeyboardEvent) => {
    const i = tabs.findIndex((t) => fileKey(t) === active);
    const to = { ArrowRight: (i + 1) % tabs.length, ArrowLeft: (i - 1 + tabs.length) % tabs.length, Home: 0, End: tabs.length - 1 }[e.key];
    if (e.key === "Delete" && active) onClose(active);
    else if (to !== undefined) {
      showTab(fileKey(tabs[to]));
      box.current?.querySelectorAll<HTMLElement>("[role=tab]")[to]?.focus();
    } else return;
    e.preventDefault();
  };

  return (
    <div ref={box} className="files" role="tablist" aria-label="Open files" onKeyDown={key}
      onFocus={() => { focused.current = true; }} onBlur={(e) => { if (e.relatedTarget && !e.relatedTarget.closest("dialog")) focused.current = false; }}>
      {tabs.map((t, i) => {
        // Files with the same name also show where they are.
        const twins = tabs.filter((_, j) => bases[j] === bases[i]), folder = names.get(folderKey(t)), dir = dirName(t.path);
        const where = twins.length < 2 ? undefined : twins.every((x) => folderKey(x) === folderKey(t)) ? dir || folder : [folder, dir].filter(Boolean).join("/");
        return <Tab key={fileKey(t)} tab={t} name={bases[i]} where={where} on={fileKey(t) === active} onClose={() => onClose(fileKey(t))} onMenu={(x, y) => onMenu(t, x, y)} />;
      })}
    </div>
  );
}

function Tab({ tab, name, where, on, onClose, onMenu }: { tab: OpenTab; name: string; where?: string; on: boolean; onClose: () => void; onMenu: (x: number, y: number) => void }) {
  const file = fileOf(tab), key = fileKey(tab);
  const lamp = lampOf(useSyncExternalStore(file.subscribe, file.get));
  return (
    <div className={on ? "file-tab file-tab--on" : "file-tab"} role="presentation" title={[tab.path, lamp.words].filter(Boolean).join(" - ")}
      onMouseDown={(e) => { if (e.button === 1) e.preventDefault(); }} onAuxClick={(e) => { if (e.button === 1) onClose(); }}
      onContextMenu={(e) => { e.preventDefault(); onMenu(e.clientX, e.clientY); }}>
      <button type="button" role="tab" id={tabId(key)} aria-label={[name, where, lamp.words].filter(Boolean).join(", ")} aria-selected={on} aria-controls={on ? panelId(key) : undefined} tabIndex={on ? 0 : -1} onClick={() => showTab(key)}>
        <i className={`dot dot--${lamp.tone}`} />
        <span className="file-tab__name">{name}</span>
        {where && <span className="file-tab__where">{where}</span>}
      </button>
      <button type="button" className="file-tab__close" tabIndex={-1} aria-label={`Close ${name}`} onClick={onClose}><Icon name="close" size={12} /></button>
    </div>
  );
}
