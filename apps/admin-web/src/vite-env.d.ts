/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Origin of the backend, for example https://exam.example.edu. Empty or unset in production means "this origin". */
  readonly VITE_API_BASE_URL?: string;
}
