import { useId, useLayoutEffect, useRef, type ReactNode } from "react";

/** A modal of the app itself. Escape and a click beside it cancel; the focus goes back to where it was. */
export function Dialog({ title, className = "", onCancel, children }: { title: string; className?: string; onCancel: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null), id = useId();
  // A layout effect: the dialog must still be on the page when it closes, or the focus is lost.
  useLayoutEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog ref={ref} className={`ask ${className}`} aria-labelledby={id}
      onCancel={(e) => { e.preventDefault(); onCancel(); }} onMouseDown={(e) => { if (e.target === ref.current) onCancel(); }}>
      <div className="ask__body">
        <h2 id={id} className="ask__title">{title}</h2>
        {children}
      </div>
    </dialog>
  );
}
