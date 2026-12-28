import React from "react";
import ReactDOM from "react-dom/client";
import { ensureSession } from "./api/client";
import { App } from "./app/App";
import "./styles/fonts.css";
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/workspace.css";

// The session says which data the engine works with. Only then is it clear whether the remembered view belongs to it.
void ensureSession().catch(() => undefined).then(() => ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
));
