/**
 * Client-side upload checks (FR-02, NFR-05). They mirror the
 * upload rules in backend/app/api/upload.py (Sprint 2: PDF only, `MAX_UPLOAD_MB`); the server
 * still validates and answers 413 / 415. Add ".docx" / ".md" here once the backend accepts them.
 */
export const ALLOWED_EXTENSIONS = [".pdf"] as const;
/** Set at build time from the backend's MAX_UPLOAD_MB (docker-compose.yml passes it through). */
export const MAX_UPLOAD_MB = Number(import.meta.env.VITE_MAX_UPLOAD_MB) || 20;
export const ACCEPT_ATTRIBUTE = ALLOWED_EXTENSIONS.join(",");

/** Returns a human-readable reason when the file cannot be uploaded, otherwise null. */
export function validateUpload(file: File): string | null {
  const name = file.name.toLowerCase();
  if (!ALLOWED_EXTENSIONS.some((ext) => name.endsWith(ext))) {
    return `${file.name}: only PDF files are supported.`;
  }
  if (file.size > MAX_UPLOAD_MB * 1024 * 1024) {
    return `${file.name}: files must be ${MAX_UPLOAD_MB} MB or smaller.`;
  }
  if (file.size === 0) {
    return `${file.name}: the file is empty.`;
  }
  return null;
}
