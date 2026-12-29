// A link such as /projects/p#notes to a part of a page that is still being loaded.
import { useEffect } from "react";
import { useLocation } from "react-router-dom";

/** Scrolls to the part with this ID as soon as its content is there. */
export function useAnchor(id: string, ready: boolean) {
  const { hash } = useLocation();
  useEffect(() => { if (ready && hash === `#${id}`) document.getElementById(id)?.scrollIntoView?.(); }, [ready, hash, id]);
}
