/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_API_BASE_URL: string
  // 'sandbox' for the sandbox build (docker-compose.sandbox.yml); unset on the live app.
  readonly VITE_APP_ENV?: string
  // Minutes of inactivity before the idle sign-out (api/activity.ts); 0 turns it off. 30 when unset.
  readonly VITE_IDLE_MINUTES?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
