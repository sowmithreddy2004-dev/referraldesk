import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App.jsx";
import PublicReferral from "./pages/PublicReferral.jsx";
import TrackPage from "./pages/TrackPage.jsx";
import "./index.css";

// Public pages for people outside the office; everything else is the coordinator app.
const path = window.location.pathname;
const Page = path.startsWith("/refer") ? PublicReferral : path.startsWith("/track") ? TrackPage : App;

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <Page />
  </React.StrictMode>
);
