import type { ApiErrorPayload } from "./types";

export class ApiError extends Error {
  code: string;
  advice: string[];
  details: Record<string, any>;
  status: number;
  constructor(status: number, payload: ApiErrorPayload) {
    super(payload.message);
    this.status = status;
    this.code = payload.code;
    this.advice = payload.advice ?? [];
    this.details = payload.details ?? {};
  }
}

type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

export async function api<T = any>(path: string, opts: { method?: Method; body?: unknown; form?: FormData; signal?: AbortSignal } = {}): Promise<T> {
  const method = opts.method ?? (opts.body !== undefined || opts.form ? "POST" : "GET");
  const headers: Record<string, string> = {};
  let body: BodyInit | undefined;
  if (opts.form) {
    body = opts.form;
  } else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  let res: Response;
  try {
    res = await fetch(`/api${path}`, { method, headers, body, signal: opts.signal });
  } catch (e) {
    throw new ApiError(0, {
      code: "network",
      message: "Cannot reach the ReelForge server. Is it still running?",
      advice: ["Check the terminal window where you started ReelForge."],
      details: {},
    });
  }
  const text = await res.text();
  let data: any = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }
  if (!res.ok) {
    const payload: ApiErrorPayload =
      data && typeof data === "object" && data.error
        ? data.error
        : { code: `http_${res.status}`, message: typeof data === "string" && data ? data.slice(0, 300) : res.statusText, advice: [], details: {} };
    throw new ApiError(res.status, payload);
  }
  return data as T;
}

export const fileUrl = (project: string, story: string, path: string, mtime?: number) =>
  `/api/projects/${encodeURIComponent(project)}/stories/${encodeURIComponent(story)}/files/${path
    .split("/")
    .map(encodeURIComponent)
    .join("/")}${mtime ? `?v=${mtime}` : ""}`;

export const projectFileUrl = (project: string, path: string) =>
  `/api/projects/${encodeURIComponent(project)}/files/${path.split("/").map(encodeURIComponent).join("/")}`;
