import L from "leaflet";

/**
 * Where the maps' pictures come from: OpenFreeMap, which is free, needs no key and allows business use.
 * A site can use another provider's picture tiles instead: VITE_MAP_TILE_URL and VITE_MAP_ATTRIBUTION
 * (SETUP.md, Maps).
 *
 * These are build settings, so they end up in the page for everyone to read: use a key the provider lets
 * you restrict to your own address.
 */
const fromBuild = (value: unknown) => (typeof value === "string" ? value.trim() : "");

const TILE_URL = fromBuild(import.meta.env.VITE_MAP_TILE_URL);

export function addMapPictures(map: L.Map) {
  map.setMaxZoom(19);
  if (TILE_URL) {
    L.tileLayer(TILE_URL, { maxZoom: 19, attribution: fromBuild(import.meta.env.VITE_MAP_ATTRIBUTION) }).addTo(map);
    return;
  }
  // OpenFreeMap is drawn by the browser's graphics (WebGL). A browser without it still shows the pins.
  if (!document.createElement("canvas").getContext("webgl2")) return;
  let closed = false;
  map.once("unload", () => (closed = true));
  import("./freeMap")
    .then(({ freeMap }) => !closed && freeMap().addTo(map))
    .catch(() => {}); // No signal: the pins still show.
}
