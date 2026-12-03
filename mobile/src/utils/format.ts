/** "₦12,345" from a decimal string or number (whole Naira; sign dropped — the caller colours/labels it). */
export function N(value: string | number | null | undefined): string {
  const n = Number(value ?? 0);
  return `${n < 0 ? '−' : ''}₦${Math.abs(Math.round(n)).toLocaleString('en-US')}`;
}

export function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
}

export function formatTime(iso: string): string {
  return new Date(iso).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' });
}

export function formatStarted(iso: string): string {
  return new Date(iso).toLocaleString('en-US', { hour: 'numeric', minute: '2-digit', month: 'short', day: 'numeric' });
}
