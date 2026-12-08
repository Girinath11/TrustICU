import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { getToken, type LiveEvent } from "./api";

type Listener = (events: LiveEvent[]) => void;
interface Live {
  connected: boolean;
  subscribe: (fn: Listener) => () => void;
}

const LiveContext = createContext<Live>({ connected: false, subscribe: () => () => {} });

/** One WebSocket per signed-in tab; pages subscribe to the events they need. */
export function LiveProvider({ children }: { children: ReactNode }) {
  const listeners = useRef(new Set<Listener>());
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let retry: number | undefined;
    let ping: number | undefined;
    let closed = false;

    const connect = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${location.host}/ws?token=${encodeURIComponent(getToken() ?? "")}`);
      ws.onopen = () => {
        setConnected(true);
        ping = window.setInterval(() => ws?.send("ping"), 25000);
      };
      ws.onmessage = (m) => {
        const { events } = JSON.parse(m.data) as { events: LiveEvent[] };
        listeners.current.forEach((fn) => fn(events));
      };
      ws.onclose = () => {
        setConnected(false);
        window.clearInterval(ping);
        if (!closed) retry = window.setTimeout(connect, 2000);
      };
    };
    connect();
    return () => {
      closed = true;
      window.clearTimeout(retry);
      window.clearInterval(ping);
      ws?.close();
    };
  }, []);

  const subscribe = (fn: Listener) => {
    listeners.current.add(fn);
    return () => listeners.current.delete(fn);
  };

  return <LiveContext.Provider value={{ connected, subscribe }}>{children}</LiveContext.Provider>;
}

export function useLive(fn: Listener) {
  const { subscribe } = useContext(LiveContext);
  const ref = useRef(fn);
  ref.current = fn;
  useEffect(() => subscribe((e) => ref.current(e)), [subscribe]);
}

export function useLiveStatus() {
  return useContext(LiveContext).connected;
}
