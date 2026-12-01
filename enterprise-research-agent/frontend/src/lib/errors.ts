import { ApiError } from "../api/client";

/** Message to show the user for any thrown value. */
export function errorMessage(err: unknown, fallback = "Something went wrong. Please try again."): string {
  return err instanceof ApiError ? err.message : fallback;
}

/**
 * Worker errors are stored as "ValueError: No extractable text found…". Drop the exception class
 * name so the user only sees the message. The worker should eventually store a user-facing text.
 */
export function userFacingError(message: string): string {
  const match = /^\s*[A-Za-z_][\w.]*(?:Error|Exception):\s+(\S[\s\S]*)$/.exec(message);
  return match ? match[1].trim() : message;
}
