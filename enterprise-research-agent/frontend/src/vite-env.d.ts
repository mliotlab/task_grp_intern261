/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Base URL of the API service, e.g. http://localhost:8000 */
  readonly VITE_API_URL?: string;
  /** "true" serves API responses from the MSW mocks in src/mocks (dev only). */
  readonly VITE_USE_MOCKS?: string;
  /** Largest upload in MB; must match the backend MAX_UPLOAD_MB (default 20). */
  readonly VITE_MAX_UPLOAD_MB?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
