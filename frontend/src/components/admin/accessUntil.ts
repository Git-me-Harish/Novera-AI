/**
 * The optional end of someone's access to the organization. The form picks a
 * day; access lasts to the end of that day in the administrator's time zone.
 */

/** "" (no end) or a yyyy-mm-dd day → the ISO instant the server stores, or null. */
export function accessUntilFromDay(day: string): string | null {
  if (!day) return null;
  const end = new Date(`${day}T23:59:59`);
  return Number.isNaN(end.getTime()) ? null : end.toISOString();
}

/** A stored instant → the yyyy-mm-dd day a date input shows. */
export function dayFromAccessUntil(value: string | null | undefined): string {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/** Tomorrow, the earliest end a form offers. */
export function earliestDay(): string {
  const tomorrow = new Date();
  tomorrow.setDate(tomorrow.getDate() + 1);
  return dayFromAccessUntil(tomorrow.toISOString());
}

export const ACCESS_UNTIL_HINT = 'Their access to this organization ends after this day.';
