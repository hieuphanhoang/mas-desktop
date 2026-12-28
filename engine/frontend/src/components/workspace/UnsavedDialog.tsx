import { useState } from "react";
import { fileKey } from "../../api/types";
import { baseName } from "../../lib/fileFacts";
import { fileOf } from "../../lib/openFile";
import type { OpenTab } from "../../lib/workspace";
import { Button } from "../ui";
import { Dialog } from "./Dialog";

/** Asks what to do with unsaved edits before their tabs close. */
export function UnsavedDialog({ tabs, onClose, onStay }: {
  /** The tabs with unsaved edits. */
  tabs: OpenTab[];
  /** Everything is saved or given up: close. */
  onClose: () => void;
  /** Nothing closes. With a tab: its save did not work, so it should be seen. */
  onStay: (tab?: OpenTab) => void;
}) {
  const [saving, setSaving] = useState(false);
  const save = async () => {
    setSaving(true);
    for (const t of tabs) if (!(await fileOf(t).save())) return onStay(t);
    onClose();
  };
  return (
    <Dialog title={tabs.length === 1 ? `Save your changes to ${baseName(tabs[0].path)}?` : `Save your changes to ${tabs.length} files?`} onCancel={() => { if (!saving) onStay(); }}>
      {tabs.length > 1 && <ul className="ask__files">{tabs.map((t) => <li key={fileKey(t)}>{t.path}</li>)}</ul>}
      <p>If you do not save, your edits are lost.</p>
      <div className="row">
        <Button variant="primary" onClick={() => void save()} disabled={saving}>{saving ? "Saving..." : "Save"}</Button>
        <Button variant="danger" onClick={onClose} disabled={saving}>Discard</Button>
        <Button onClick={() => onStay()} disabled={saving}>Cancel</Button>
      </div>
    </Dialog>
  );
}
