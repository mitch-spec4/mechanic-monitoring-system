import { maplibreGL } from "@maplibre/maplibre-gl-leaflet";
import { setWorkerUrl } from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import "maplibre-gl/dist/maplibre-gl.css";

// Loaded only when a map opens: the drawing library is big. Its worker comes from the app's own address,
// the only place the page's security policy lets one come from.
setWorkerUrl(workerUrl);

export const freeMap = () => maplibreGL({ style: "https://tiles.openfreemap.org/styles/liberty" });
