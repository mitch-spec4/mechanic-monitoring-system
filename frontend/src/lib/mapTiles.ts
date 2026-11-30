/**
 * Where the maps' pictures come from. The default is OpenStreetMap's own server: fine for development and
 * demos, but its usage policy rules out a busy production site, so a live site sets VITE_MAP_TILE_URL (and
 * VITE_MAP_ATTRIBUTION) to a tile provider it has an agreement with (SETUP.md, Maps).
 *
 * These are build settings, so they end up in the page for everyone to read: use a key the provider lets
 * you restrict to your own address.
 */
const fromBuild = (value: unknown) => (typeof value === "string" ? value.trim() : "");

export const TILE_URL = fromBuild(import.meta.env.VITE_MAP_TILE_URL) || "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
export const TILE_ATTRIBUTION =
  fromBuild(import.meta.env.VITE_MAP_ATTRIBUTION) || '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
