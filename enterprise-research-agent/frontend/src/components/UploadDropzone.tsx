import { type DragEvent, useState } from "react";

import { ACCEPT_ATTRIBUTE, MAX_UPLOAD_MB } from "../lib/files";
import { UploadCloudIcon } from "./icons";

interface UploadDropzoneProps {
  onFiles: (files: File[]) => void;
  busy: boolean;
}

/** Click-to-browse or drag-and-drop area. The real <input type="file"> stays keyboard focusable. */
export function UploadDropzone({ onFiles, busy }: UploadDropzoneProps) {
  const [dragging, setDragging] = useState(false);

  function onDrop(e: DragEvent<HTMLLabelElement>) {
    e.preventDefault();
    setDragging(false);
    if (busy) return;
    const files = Array.from(e.dataTransfer.files);
    if (files.length) onFiles(files);
  }

  return (
    <label
      className={`dropzone${dragging ? " is-dragging" : ""}${busy ? " is-busy" : ""}`}
      onDragOver={(e) => {
        e.preventDefault();
        if (!busy) setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={onDrop}
    >
      <input
        type="file"
        className="visually-hidden"
        accept={ACCEPT_ATTRIBUTE}
        multiple
        disabled={busy}
        aria-label="Upload documents"
        onChange={(e) => {
          const files = Array.from(e.target.files ?? []);
          e.target.value = ""; // allow picking the same file again
          if (files.length) onFiles(files);
        }}
      />
      <span className="dropzone-icon">
        {busy ? <span className="spinner spinner-primary" /> : <UploadCloudIcon size={22} />}
      </span>
      <span className="dropzone-title">
        {busy ? (
          "Uploading…"
        ) : (
          <>
            <span className="dropzone-link">Choose files</span> or drag them here
          </>
        )}
      </span>
      <span className="dropzone-hint">PDF · up to {MAX_UPLOAD_MB} MB each</span>
    </label>
  );
}
