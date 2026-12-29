// Text that the Owner is writing, kept while they look at another page. Only in memory: a new start forgets it.
import { useState } from "react";

const drafts = new Map<string, string>();
export const forgetDrafts = () => drafts.clear();
export const hasDraft = (place: string) => drafts.has(place);
export const dropDraft = (...places: string[]) => places.forEach((place) => drafts.delete(place));

/** useState for a text that is kept under `place`. An empty text is nothing to keep. */
export function useDraft(place: string, start = ""): [string, (text: string) => void] {
  const [text, setText] = useState(() => drafts.get(place) ?? start);
  return [text, (next) => {
    setText(next);
    if (next) drafts.set(place, next);
    else drafts.delete(place);
  }];
}
