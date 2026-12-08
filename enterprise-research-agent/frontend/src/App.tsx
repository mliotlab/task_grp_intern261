import { Link, Navigate, NavLink, Outlet, Route, Routes } from "react-router-dom";

import { AuthProvider } from "./auth/AuthProvider";
import { useAuth } from "./auth/context";
import { RequireAuth } from "./auth/RequireAuth";
import { FolderIcon, HistoryIcon, LogoMark, LogOutIcon, SearchIcon } from "./components/icons";
import CollectionsPage from "./pages/CollectionsPage";
import LoginPage from "./pages/LoginPage";
import HistoryPage from "./pages/HistoryPage";
import ResearchPage from "./pages/ResearchPage";

function initials(email: string): string {
  return email.slice(0, 2).toUpperCase();
}

/** Header + content area for every signed-in page. */
function AppShell() {
  const { user, logout } = useAuth();

  return (
    <div className="app">
      <header className="site-header">
        <div className="site-header-inner">
          <Link to="/" className="brand">
            <LogoMark size={28} />
            <span>Enterprise Research Agent</span>
          </Link>

          <nav className="site-nav" aria-label="Main">
            <NavLink to="/collections" className="nav-link">
              <FolderIcon size={16} />
              Collections
            </NavLink>
            <NavLink to="/research" className="nav-link">
              <SearchIcon size={16} />
              Research
            </NavLink>
            <NavLink to="/history" className="nav-link"><HistoryIcon size={16} />History</NavLink>
          </nav>

          <div className="site-account">
            {user && (
              <span className="account-chip">
                <span className="avatar" aria-hidden="true">
                  {initials(user.email)}
                </span>
                <span className="account-email">{user.email}</span>
              </span>
            )}
            <button type="button" className="button button-ghost button-sm" onClick={logout}>
              <LogOutIcon size={16} />
              <span className="sign-out-label">Sign out</span>
            </button>
          </div>
        </div>
      </header>
      <main className="app-main">
        <Outlet />
      </main>
    </div>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route element={<RequireAuth />}>
          <Route element={<AppShell />}>
            <Route path="/" element={<Navigate to="/collections" replace />} />
            <Route path="/collections" element={<CollectionsPage />} />
            <Route path="/collections/:collectionId" element={<CollectionsPage />} />
            <Route path="/research" element={<ResearchPage />} />
            <Route path="/history" element={<HistoryPage />} />
            <Route path="/research/:jobId" element={<ResearchPage />} />
          </Route>
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AuthProvider>
  );
}
