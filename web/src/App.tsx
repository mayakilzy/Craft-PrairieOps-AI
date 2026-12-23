import { NavLink, Route, Routes, Navigate, useLocation } from "react-router-dom";
import type { ReactElement } from "react";
import { DemoBadge } from "./components/DemoBadge";
import { UserMenu } from "./components/UserMenu";
import { ApiStatusIndicator } from "./components/ApiStatusIndicator";
import { AuthProvider, useAuth } from "./auth/AuthContext";
import { HomePage } from "./pages/HomePage";
import { LoginPage } from "./pages/LoginPage";
import { FarmPortal } from "./pages/FarmPortal";
import { GovernancePage } from "./pages/GovernancePage";
import { IndustrialPortal } from "./pages/IndustrialPortal";
import { RegionalPortal } from "./pages/RegionalPortal";
import { RoboticsLab } from "./pages/RoboticsLab";

const NAV_ITEMS = [
  { to: "/", label: "Home", end: true },
  { to: "/farm", label: "Farm" },
  { to: "/governance", label: "Governance" },
  { to: "/industrial", label: "Industrial" },
  { to: "/regional", label: "Regional" },
  { to: "/robotics", label: "Robotics Lab" },
];

/** Redirect unauthenticated visitors to the sign-in page (state-driven). */
function RequireAuth({ children }: { children: ReactElement }) {
  const { me, loading } = useAuth();
  const location = useLocation();
  if (loading) {
    return (
      <div className="portal">
        <p className="muted">Checking your session…</p>
      </div>
    );
  }
  if (!me) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }
  return children;
}

/** Session-expired banner; the shell clears it when the user acts. */
function SessionExpiredBanner() {
  const { sessionExpired, clearSessionExpired } = useAuth();
  if (!sessionExpired) return null;
  return (
    <div className="session-banner" role="alert">
      <span>
        Your session is no longer valid (signed out or expired). Sign in
        again to continue.
      </span>
      <button type="button" className="small" onClick={clearSessionExpired}>
        Dismiss
      </button>
    </div>
  );
}

function Shell() {
  const { me } = useAuth();
  // Identity of the active tenant view: changes on login, org switch and
  // logout; used as a React key so org-scoped routes remount cleanly.
  const orgKey = me ? `${me.user.ref}@${me.org.ref}` : "anonymous";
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
          {me ? <UserMenu /> : <NavLink to="/login" className="nav-link signin-link">Sign in</NavLink>}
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
      <SessionExpiredBanner />
      <main id="main" className="app-main">
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/login" element={<LoginPage />} />
          {/*
            Org-scoped routes are keyed by the active organization (review-01
            Task 4): switching orgs or losing the session remounts them, so
            the previous organization's data can never stay on screen and no
            stale in-flight response can repopulate it.
          */}
          <Route
            path="/farm"
            element={
              <RequireAuth>
                <FarmPortal key={`farm-${orgKey}`} />
              </RequireAuth>
            }
          />
          <Route
            path="/governance"
            element={
              <RequireAuth>
                <GovernancePage key={`gov-${orgKey}`} />
              </RequireAuth>
            }
          />
          <Route
            path="/industrial"
            element={<IndustrialPortal key={`ind-${orgKey}`} />}
          />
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

/** Responsive application shell: header, portals navigation, routes. */
export function App() {
  return (
    <AuthProvider>
      <Shell />
    </AuthProvider>
  );
}
