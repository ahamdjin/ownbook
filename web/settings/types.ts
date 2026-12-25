// Same host callbacks as inline transaction editors. All writes use the current revision.
export type SettingsProps = {
  b: Record<string, any>;
  id: string;
  api: (path: string, payload?: Record<string, unknown>) => Promise<any>;
  action: (payload: Record<string, unknown>, message?: string) => Promise<void>;
  saveAux: (payload: Record<string, unknown>) => Promise<any>;
  reload: () => Promise<unknown>;
  checkBook: () => Promise<void>;
  busy: boolean;
  error: string;
  err: (message: string) => void;
  toast: (message: string) => void;
  msg: string;
};
