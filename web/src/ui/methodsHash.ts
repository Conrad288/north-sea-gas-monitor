// The methods page's address: App.tsx shows it instead of the map while the URL's hash is this. Its own module, so
// Panels.tsx and Methods.tsx (which imports from Panels.tsx) both use it without importing each other in a circle.
export const METHODS_HASH = '#methods';
