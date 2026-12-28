import { useLayoutEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";

export interface MenuItem { label: string; keys?: string; run: () => void }

/** A small menu at the pointer. The arrow keys move in it; anything beside it closes it, and the focus goes back. */
export function Menu({ x, y, items, onClose }: { x: number; y: number; items: MenuItem[]; onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null), close = useRef(onClose);
  close.current = onClose;
  const [place, setPlace] = useState({ left: x, top: y });
  useLayoutEffect(() => {
    const box = ref.current!, before = document.activeElement as HTMLElement | null;
    setPlace({ left: Math.max(4, Math.min(x, window.innerWidth - box.offsetWidth - 4)), top: Math.max(4, Math.min(y, window.innerHeight - box.offsetHeight - 4)) });
    box.querySelector("button")?.focus();
    const away = (e: Event) => { if (!(e.target instanceof Node && box.contains(e.target))) close.current(); };
    const events = ["pointerdown", "wheel", "resize", "blur"];
    events.forEach((name) => window.addEventListener(name, away, name !== "blur"));
    return () => {
      events.forEach((name) => window.removeEventListener(name, away, name !== "blur"));
      if (box.contains(document.activeElement)) before?.focus({ preventScroll: true });
    };
  }, [x, y]);

  const key = (e: React.KeyboardEvent) => {
    const all = [...ref.current!.querySelectorAll("button")], at = all.indexOf(document.activeElement as HTMLButtonElement);
    const to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: all.length - 1 }[e.key];
    if (to !== undefined) all[(to + all.length) % all.length].focus();
    else if (e.key === "Escape" || e.key === "Tab") onClose();
    else return;
    e.preventDefault();
    e.stopPropagation();
  };
  return (
    <div ref={ref} className="menu" role="menu" style={place} onKeyDown={key} onContextMenu={(e) => e.preventDefault()}>
      {items.map((item) => (
        // closed first, so that the focus is back where the action needs it
        <button key={item.label} type="button" role="menuitem" tabIndex={-1} onClick={() => { flushSync(onClose); item.run(); }}>
          <span>{item.label}</span>{item.keys && <kbd>{item.keys}</kbd>}
        </button>
      ))}
    </div>
  );
}
