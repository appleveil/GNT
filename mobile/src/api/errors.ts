/**
 * Port of frontend/src/utils/apiError.js. DRF error shapes handled:
 *   {"detail": "..."}, {"field": ["msg"]}, {"non_field_errors": [...]},
 *   {"errors": [...]}, a plain string, or no body at all (network failure).
 * `fields` maps field name -> first message; `message` is always one string.
 */
export class ApiError extends Error {
  status: number | null;
  data: unknown;
  constructor(message: string, status: number | null, data: unknown) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

export type ReadError = { message: string; fields: Record<string, string> };

export function readApiError(err: unknown, fallback = 'Something went wrong. Try again.'): ReadError {
  const data = err instanceof ApiError ? err.data : undefined;
  if (!data) {
    return { message: err instanceof ApiError && err.status === null ? 'Cannot reach the server. Check your connection.' : fallback, fields: {} };
  }
  if (typeof data === 'string') return { message: data, fields: {} };

  const fields: Record<string, string> = {};
  let message: string | null = null;

  for (const [key, value] of Object.entries(data as Record<string, unknown>)) {
    const text = Array.isArray(value) ? String(value[0]) : value ? String(value) : '';
    if (key === 'detail') {
      message = text;
    } else if (key === 'non_field_errors' || key === 'errors') {
      message = Array.isArray(value) ? value.join(' ') : text;
    } else if (text) {
      fields[key] = text;
    }
  }

  if (!message) {
    const first = Object.keys(fields)[0];
    message = first ? fields[first] : fallback;
  }
  return { message, fields };
}
