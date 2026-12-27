import React from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App.jsx";
import "./styles.css";

if (import.meta.env.MODE === "shop" && location.hash.startsWith("#listing/")) {
  location.replace("/classic" + location.hash);
} else createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
