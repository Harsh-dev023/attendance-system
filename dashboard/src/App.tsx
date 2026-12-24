import { useEffect } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { refreshSession } from "./api/client";
import { Layout } from "./components/Layout";
import { Attendance } from "./pages/Attendance";
import { Audit } from "./pages/Audit";
import { Cameras } from "./pages/Cameras";
import { Groups } from "./pages/Groups";
import { Kiosk, KioskPicker } from "./pages/Kiosk";
import { Login } from "./pages/Login";
import { Overview } from "./pages/Overview";
import { People } from "./pages/People";
import { Reports } from "./pages/Reports";
import { Users } from "./pages/Users";
import { useAuth } from "./stores/auth";

export function App() {
  const { token, user, booting, setBooting } = useAuth();

  useEffect(() => {
    refreshSession().finally(() => setBooting(false)); // restore the session from the refresh cookie
  }, [setBooting]);

  if (booting) return <div className="boot">Loading…</div>;
  if (!token || !user) return <Login />;
  const admin = user.role === "admin";
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/kiosk/:cameraName" element={<Kiosk />} />
        {user.role === "kiosk" ? (
          <Route path="*" element={<KioskPicker />} />
        ) : (
          <Route element={<Layout />}>
            <Route path="/" element={<Overview />} />
            <Route path="/attendance" element={<Attendance />} />
            <Route path="/reports" element={<Reports />} />
            <Route path="/people" element={<People />} />
            {admin && <Route path="/groups" element={<Groups />} />}
            {admin && <Route path="/cameras" element={<Cameras />} />}
            {admin && <Route path="/users" element={<Users />} />}
            {admin && <Route path="/audit" element={<Audit />} />}
            <Route path="/kiosk" element={<KioskPicker />} />
            <Route path="*" element={<Navigate to="/" />} />
          </Route>
        )}
      </Routes>
    </BrowserRouter>
  );
}
