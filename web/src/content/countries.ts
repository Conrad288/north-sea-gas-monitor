// Country names for the ISO 3166-1 alpha-2 codes the data uses (network.geojson, nominations.json). TEXT ONLY.
export const COUNTRY_NAMES: Record<string, string> = {
  BE: 'Belgium',
  DE: 'Germany',
  DK: 'Denmark',
  FR: 'France',
  GB: 'UK',
  NL: 'Netherlands',
  NO: 'Norway',
  PL: 'Poland',
};

/** The country's name, or the code itself when it is not listed (never an empty string). */
export const countryName = (code: string | null | undefined): string => (code ? (COUNTRY_NAMES[code] ?? code) : '');
