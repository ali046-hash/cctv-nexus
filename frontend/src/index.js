import React from "react";
import ReactDOM from "react-dom/client";
import "@/fonts";
import "@/theme/palette.css";
import "@/index.css";
import App from "@/App";
import { applyTheme, storedTheme } from "@/theme/themes";

// The theme of the last user on this PC until the account's own choice arrives (no white flash)
applyTheme(storedTheme());

const root = ReactDOM.createRoot(document.getElementById("root"));
root.render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
