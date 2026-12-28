import type { TextEncoding } from "../../api/types";
import { ENCODINGS, LINE_ENDINGS, READ_ONLY, fileSize, writerWarnings } from "../../lib/fileFacts";
import type { FileSnapshot } from "../../lib/openFile";

/** The line below the text: how the file is stored, and why it cannot be edited or who else could change it. */
export function FileStatus({ doc, disk, onEncoding }: { doc: NonNullable<FileSnapshot["doc"]>; disk: FileSnapshot["disk"]; onEncoding: (encoding?: TextEncoding) => void }) {
  const { encoding, encoding_source: source } = doc;
  const warnings = doc.read_only_reason ? [] : writerWarnings(disk?.writers ?? []);
  return (
    <footer className="file__status">
      {encoding && (source === "bom" || source === "guessed"
        ? <span>{ENCODINGS[encoding]}{source === "guessed" && " (a guess)"}</span>
        : <EncodingSelect value={encoding} first={source === "chosen" ? "Detect automatically" : undefined} onChange={onEncoding} />)}
      {doc.bom && <span>with BOM</span>}
      {doc.line_endings && <span>{LINE_ENDINGS[doc.line_endings]}</span>}
      <span>{fileSize(doc.size)}</span>
      {doc.read_only_reason && <span className="file__lock">{READ_ONLY[doc.read_only_reason]}</span>}
      <span className="file__writers" role="status">{warnings.join(" ")}</span>
    </footer>
  );
}

/** `first` is an extra entry above the encodings; it stands for undefined. */
export function EncodingSelect({ value, first, onChange }: { value?: TextEncoding; first?: string; onChange: (encoding?: TextEncoding) => void }) {
  return (
    <select className="file__encoding" aria-label="Encoding" value={value ?? ""} onChange={(e) => onChange((e.target.value || undefined) as TextEncoding | undefined)}>
      {first && <option value="" disabled={!value}>{first}</option>}
      {Object.entries(ENCODINGS).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
    </select>
  );
}
