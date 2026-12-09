// Number and time formats shared by the map labels, the headline, the panels and the tooltips.

/** "67.4" for 67.4 mcm/d: one decimal everywhere on the site. */
export const formatMcmd = (value: number): string => value.toFixed(1);

/** "60.1%" for 60.11 % full. */
export const formatPct = (value: number): string => `${value.toFixed(1)}%`;

/** "680.6 TWh". */
export const formatTwh = (value: number): string => `${value.toFixed(1)} TWh`;

/** "79.44": prices in EUR/MWh to the cent, as the market quotes them. */
export const formatEur = (value: number): string => value.toFixed(2);

/** A change with its sign: "+1.20", "−0.85" (a true minus sign), "0.00". */
export const formatSigned = (value: number, decimals = 2): string => {
  const text = Math.abs(value).toFixed(decimals);
  if (Number(text) === 0) return text;
  return `${value > 0 ? '+' : '−'}${text}`;
};

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** "7 Dec 06:52 UTC" for "2026-12-07T06:52:00Z": a short UTC time for running text. */
export const formatShortUtc = (timestamp: string): string =>
  `${Number(timestamp.slice(8, 10))} ${MONTHS[Number(timestamp.slice(5, 7)) - 1]} ${timestamp.slice(11, 16)} UTC`;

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

const osloParts = (timestamp: string) =>
  Object.fromEntries(OSLO.formatToParts(new Date(timestamp)).map((p) => [p.type, p.value]));

/** "2026-12-01 06:00 Oslo" for "2026-12-01T05:00:00Z": the time the Norwegian operator means. */
export function formatOslo(timestamp: string): string {
  const parts = osloParts(timestamp);
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute} Oslo`;
}

/** "16:13 Oslo" for "2026-12-09T15:13:10Z": the time of day only, for "updated 16:13 Oslo". */
export function formatOsloTime(timestamp: string): string {
  const parts = osloParts(timestamp);
  return `${parts.hour}:${parts.minute} Oslo`;
}

/** A calendar day in words, for plain sentences: "2027-01-01" or a UTC timestamp -> "1 Jan 2027". */
export const formatDay = (isoDate: string): string => {
  const [year, month, day] = isoDate.slice(0, 10).split('-').map(Number);
  return `${day} ${MONTHS[month! - 1]} ${year}`;
};
