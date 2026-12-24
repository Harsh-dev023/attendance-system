import { NavLink, Outlet } from "react-router-dom";
import { api } from "../api/client";
import { useLiveFeed } from "../hooks/useLiveFeed";
import { useOnline } from "../hooks/useOnline";
import { useAuth } from "../stores/auth";
import { useLive } from "../stores/live";

const links: [string, string, ("admin" | "teacher" | "viewer")[]][] = [
  ["/", "Overview", ["admin", "teacher", "viewer"]],
  ["/attendance", "Attendance", ["admin", "teacher", "viewer"]],
  ["/reports", "Reports", ["admin", "teacher", "viewer"]],
  ["/people", "People", ["admin", "teacher", "viewer"]],
  ["/groups", "Classes & holidays", ["admin"]],
  ["/cameras", "Cameras", ["admin"]],
  ["/kiosk", "Kiosk mode", ["admin", "teacher"]],
  ["/users", "Users", ["admin"]],
  ["/audit", "Audit log", ["admin"]],
];

export function Layout() {
  useLiveFeed();
  const online = useOnline();
  const connected = useLive((s) => s.connected);
  const { user, clear } = useAuth();

  async function signOut() {
    await api.logout().catch(() => {});
    clear();
  }

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">Face Attendance</div>
        <nav>
          {links
            .filter(([, , roles]) => user && roles.includes(user.role as never))
            .map(([to, label]) => (
              <NavLink key={to} to={to} end={to === "/"}>{label}</NavLink>
            ))}
        </nav>
        <div className="sidebar-foot">
          <div>
            <span className={`dot ${connected ? "on" : "off"}`} /> {connected ? "Live" : "Reconnecting…"}
          </div>
          <div className="who">
            {user?.username} <span className="muted">({user?.role})</span>
            <button className="link" onClick={signOut}>Sign out</button>
          </div>
        </div>
      </aside>
      <main className="content">
        {!online && (
          <div className="banner warn" role="alert">
            You're offline. Figures on screen may be out of date, and changes can't be saved until the connection is back.
          </div>
        )}
        <Outlet />
      </main>
    </div>
  );
}
