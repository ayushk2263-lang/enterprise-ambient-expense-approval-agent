/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Base URL of the ExpensIQ API, including the version prefix. */
  readonly VITE_API_BASE_URL?: string;
  readonly VITE_APP_NAME?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
