import React from "react";
import ReactDOM from "react-dom/client";
import "@fontsource-variable/inter";
import "@fontsource-variable/plus-jakarta-sans";
import "./styles/order";
import App from "./App";
// Set the theme before the first paint, so a dark-mode user doesn't see a white flash.
import "./lib/theme";
import { startPwa } from "./offline/pwa";

// The installable app: its service worker, "Update ready", and the install offer (which comes early).
startPwa();

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);

// After a new version is deployed, an open tab may ask for a screen file that no longer exists:
// load the new version once instead of showing a broken screen.
window.addEventListener("vite:preloadError", (event) => {
  try {
    if (sessionStorage.getItem("reloadedForUpdate")) return;
    sessionStorage.setItem("reloadedForUpdate", "1");
  } catch {
    return;
  }
  event.preventDefault();
  window.location.reload();
});
