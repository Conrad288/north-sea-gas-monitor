// Number and time formats shared by the map labels, the headline, the panels and the tooltips.

/** "67.4" for 67.4 mcm/d: one decimal everywhere on the site. */
export const formatMcmd = (value: number): string => value.toFixed(1);

/** "60.1%" for 60.11 % full. */
export const formatPct = (value: number): string => `${value.toFixed(1)}%`;

/** "680.6 TWh". */
export const formatTwh = (value: number): string => `${value.toFixed(1)} TWh`;

/**
 * "2026-12-08 05:00 UTC" for "2026-12-08T05:00:00Z". Shown in UTC, as stored, so the time does not depend on the
 * reader's time zone and matches the JSON exactly.
 */
export const formatUtc = (timestamp: string): string => `${timestamp.slice(0, 10)} ${timestamp.slice(11, 16)} UTC`;

/** The same for a browser-clock time in milliseconds. */
export const formatUtcMs = (ms: number): string => formatUtc(new Date(ms).toISOString());

// Oslo local time, from the browser's own time-zone tables (Intl): CET in winter, CEST in summer. No request.
const OSLO = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Europe/Oslo',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
});

/** "2026-12-01 06:00 Oslo" for "2026-12-01T05:00:00Z": the time the Norwegian operator means. */
export function formatOslo(timestamp: string): string {
  const parts = Object.fromEntries(OSLO.formatToParts(new Date(timestamp)).map((p) => [p.type, p.value]));
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute} Oslo`;
}
