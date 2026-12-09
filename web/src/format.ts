// Number and time formats shared by the map labels, the headline and the tooltips.

/** "67.4" for 67.4 mcm/d: one decimal everywhere on the site. */
export const formatMcmd = (value: number): string => value.toFixed(1);

/**
 * "2026-12-08 05:00 UTC" for "2026-12-08T05:00:00Z". Shown in UTC, as stored, so the time does not depend on the
 * reader's time zone and matches the JSON exactly.
 */
export const formatUtc = (timestamp: string): string => `${timestamp.slice(0, 10)} ${timestamp.slice(11, 16)} UTC`;
