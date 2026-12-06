/**
 * Calls to this extension's server API (`<base_url>/mpp/api/...`). Jupyter's own request helper adds the
 * login token and XSRF header; the platform credential never reaches the browser (the server extension holds it).
 */
import { URLExt } from '@jupyterlab/coreutils';
import { ServerConnection } from '@jupyterlab/services';

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number
  ) {
    super(message);
  }
}

export async function api<T = any>(
  path: string,
  options: { method?: string; body?: unknown; query?: Record<string, string>; headers?: Record<string, string> } = {}
): Promise<T> {
  const settings = ServerConnection.makeSettings();
  let url = URLExt.join(settings.baseUrl, 'mpp', 'api', path);
  if (options.query) {
    url += '?' + new URLSearchParams(options.query).toString();
  }
  const init: RequestInit = { method: options.method ?? 'GET', headers: options.headers };
  if (options.body !== undefined) {
    init.body = JSON.stringify(options.body);
    init.headers = { 'Content-Type': 'application/json', ...(options.headers ?? {}) };
  }
  let response: Response;
  try {
    response = await ServerConnection.makeRequest(url, init, settings);
  } catch (error) {
    throw new ApiError('JupyterLab server not reachable.', 0);
  }
  const text = await response.text();
  let data: any = {};
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { error: { message: text.slice(0, 300) } };
  }
  if (!response.ok) {
    throw new ApiError(data?.error?.message || response.statusText, response.status);
  }
  return data as T;
}

/** The platform's REST API, through the server extension's allow-listed proxy. */
export function platform<T = any>(path: string, options: Parameters<typeof api>[1] = {}): Promise<T> {
  return api<T>('platform/' + path.replace(/^\//, ''), options);
}

export interface IProject {
  slug: string;
  name: string;
  template?: string;
  has_env: boolean;
}

const PROJECT_KEY = 'mpp-jupyterlab:project';

/** The project the panels work on (shared by all panels; remembered in this browser). */
export const currentProject = {
  get(): string {
    return window.localStorage.getItem(PROJECT_KEY) ?? '';
  },
  set(slug: string): void {
    window.localStorage.setItem(PROJECT_KEY, slug);
    window.dispatchEvent(new CustomEvent('mpp-project-changed', { detail: slug }));
  }
};

export function newIdempotencyKey(): string {
  const bytes = new Uint8Array(16);
  window.crypto.getRandomValues(bytes);
  return Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
}
