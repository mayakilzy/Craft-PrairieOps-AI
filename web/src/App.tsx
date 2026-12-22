import { NavLink, Route, Routes } from "react-router-dom";
import { DemoBadge } from "./components/DemoBadge";
import { PersonaSelector } from "./components/PersonaSelector";
import { ApiStatusIndicator } from "./components/ApiStatusIndicator";
import { HomePage } from "./pages/HomePage";
import { FarmPortal } from "./pages/FarmPortal";
import { IndustrialPortal } from "./pages/IndustrialPortal";
import { RegionalPortal } from "./pages/RegionalPortal";
import { RoboticsLab } from "./pages/RoboticsLab";

const NAV_ITEMS = [
  { to: "/", label: "Home", end: true },
  { to: "/farm", label: "Farm" },
  { to: "/industrial", label: "Industrial" },
  { to: "/regional", label: "Regional" },
  { to: "/robotics", label: "Robotics Lab" },
];

/** Responsive application shell: header, portals navigation, routes. */
export function App() {
  return (
    <div className="app">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <header className="app-header">
        <div className="brand-row">
          <span className="brand">
            Craft <strong>PrairieOps</strong> AI
          </span>
          <DemoBadge />
        </div>
        <div className="header-tools">
          <ApiStatusIndicator />
          <PersonaSelector />
        </div>
        <nav className="main-nav" aria-label="Portals">
          <ul>
            {NAV_ITEMS.map((item) => (
              <li key={item.to}>
                <NavLink
                  to={item.to}
                  end={item.end}
                  className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}
                >
                  {item.label}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
      </header>
      <main id="main" className="app-main">
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/farm" element={<FarmPortal />} />
          <Route path="/industrial" element={<IndustrialPortal />} />
          <Route path="/regional" element={<RegionalPortal />} />
          <Route path="/robotics" element={<RoboticsLab />} />
          <Route
            path="*"
            element={
              <div className="portal">
                <h1>Page not found</h1>
                <p>The requested page does not exist in this application.</p>
              </div>
            }
          />
        </Routes>
      </main>
      <footer className="app-footer">
        <p>
          Demo environment — all data is SYNTHETIC. Platform under staged
          construction; see MODULE_MAP.md and the phase reports in docs/reports/.
        </p>
      </footer>
    </div>
  );
}
