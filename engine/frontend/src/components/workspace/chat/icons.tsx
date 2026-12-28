// Icons of the chat, drawn like the others in components/icons.tsx: a 24 px grid and 1.6 px strokes.
import type { ChatStep } from "../../../api/chats";

const P = {
  chat: "M4 5h16v11H9l-5 4V5Z M8 9h8 M8 12h5",
  chats: "M4 6.5h16 M4 12h16 M4 17.5h10",
  rename: "M4 20l1-4.5L16 4.5l3.5 3.5L8.5 19 4 20Z M13.5 7l3.5 3.5",
  remove: "M5 7h14 M9.5 7V4.5h5V7 M7 7l1 12.5h8L17 7 M10.5 10.5v5.5 M13.5 10.5v5.5",
  add: "M4 5h16v11H9l-5 4V5Z M12 8v5 M9.5 10.5h5",
  send: "M12 19V5 M6 11l6-6 6 6",
  down: "M12 5v14 M6 13l6 6 6-6",
  copy: "M9 9h11v11H9z M15 9V4H4v11h5",
  list: "M4 7h5l2 2h9v10H4V7Z",
  find: "M10.5 4.5a6 6 0 1 1 0 12 6 6 0 0 1 0-12Z M15 15l4.5 4.5",
  read: "M7 3.5h7l4 4V20.5H7V3.5Z M14 3.5v4h4 M9.5 12h6 M9.5 15.5h6",
  search: "M4 6.5h9 M4 11h6 M4 15.5h5 M15 10.5a3.5 3.5 0 1 1 0 7 3.5 3.5 0 0 1 0-7Z M17.6 16.6 20 19",
  command: "M4 5h16v14H4z M7.5 9.5 10 12l-2.5 2.5 M12 15h4.5",
  other: "M12 8.5a3.5 3.5 0 1 1 0 7 3.5 3.5 0 0 1 0-7Z",
} satisfies Record<string, string> & Record<ChatStep["kind"], string>;

export function ChatIcon({ name, size = 16 }: { name: keyof typeof P; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.6} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d={P[name]} />
    </svg>
  );
}
