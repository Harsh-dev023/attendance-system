import { useEffect } from "react";
import { api, refreshSession } from "../api/client";
import { useAuth } from "../stores/auth";
import { useLive } from "../stores/live";

/** Keeps one WebSocket open to the backend while signed in, reconnecting if it drops.
 *  After a reconnect it refetches recent events, so nothing missed while offline is lost. */
export function useLiveFeed() {
  const token = useAuth((s) => s.token);
  useEffect(() => {
    if (!token) return;
    let ws: WebSocket | null = null;
    let closed = false;
    let retry = 1000;
    let ping: number | undefined;
    let timer: number | undefined;
    const { setConnected, push, seed } = useLive.getState();

    const connect = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${location.host}/api/ws/live`);
      ws.onopen = () => ws?.send(JSON.stringify({ token: useAuth.getState().token }));
      ws.onmessage = (m) => {
        let msg: any;
        try {
          msg = JSON.parse(m.data);
        } catch {
          return;
        }
        if (msg.type === "ready") {
          setConnected(true);
          retry = 1000;
          api.events(30).then(seed).catch(() => {});
          window.clearInterval(ping);
          ping = window.setInterval(() => ws?.readyState === 1 && ws.send("ping"), 25000);
        } else if (msg.type === "event") push(msg.event);
      };
      ws.onclose = async (e) => {
        setConnected(false);
        window.clearInterval(ping);
        if (closed) return;
        if (e.code === 4401 && !(await refreshSession())) return; // token expired and can't be renewed
        timer = window.setTimeout(connect, retry);
        retry = Math.min(retry * 2, 15000);
      };
    };
    connect();
    return () => {
      closed = true;
      window.clearInterval(ping);
      window.clearTimeout(timer);
      ws?.close();
    };
  }, [token]);
}
