import { Navigate, Outlet, useLocation } from "react-router-dom";

import { useAuth } from "./context";

/** Layout route: renders child routes when signed in, otherwise sends the user to /login. */
export function RequireAuth() {
  const { isAuthenticated } = useAuth();
  const location = useLocation();

  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: location }} />;
  }
  return <Outlet />;
}
