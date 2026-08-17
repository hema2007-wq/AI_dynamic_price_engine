import { createContext, ReactNode, useContext, useEffect, useRef, useState } from "react";
import { getOperatorToken, setOperatorToken } from "./api";
import { StreamEvent, useEvents } from "./useEvents";

interface AppContextValue {
  connected: boolean;
  lastEvent: StreamEvent | null;
  token: string;
  setToken: (value: string) => void;
  // Every raw event, unthrottled -- for the one page (Replay's live feed)
  // that genuinely wants per-SKU granularity. Returns an unsubscribe fn.
  subscribeRaw: (fn: (event: StreamEvent) => void) => () => void;
}

const AppContext = createContext<AppContextValue | null>(null);

// One WebSocket subscription (useEvents) shared across every page via
// context, instead of each page opening its own connection. During an
// active Replay run, a single simulated day can emit hundreds to
// thousands of `cycle_result` events (one per SKU) in a fast burst --
// funneling every one of those straight into React state made every
// consumer of useApp() re-render on every single message, which is what
// caused the whole app to lag. `lastEvent` is now throttled to a fixed
// rate (trailing edge, ~4/sec) since no page needs more than that to stay
// current; pages that truly need every event use `subscribeRaw` instead,
// which is a plain callback list and never touches React state itself.
const THROTTLE_MS = 250;

export function AppProvider({ children }: { children: ReactNode }) {
  const [lastEvent, setLastEvent] = useState<StreamEvent | null>(null);
  const [token, setTokenState] = useState(getOperatorToken());
  const listenersRef = useRef(new Set<(event: StreamEvent) => void>());
  const pendingRef = useRef<StreamEvent | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const { connected } = useEvents((event) => {
    listenersRef.current.forEach((fn) => fn(event));

    pendingRef.current = event;
    if (timerRef.current === null) {
      timerRef.current = setTimeout(() => {
        timerRef.current = null;
        setLastEvent(pendingRef.current);
      }, THROTTLE_MS);
    }
  });

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) clearTimeout(timerRef.current);
    };
  }, []);

  function setToken(value: string) {
    setTokenState(value);
    setOperatorToken(value);
  }

  function subscribeRaw(fn: (event: StreamEvent) => void) {
    listenersRef.current.add(fn);
    return () => listenersRef.current.delete(fn);
  }

  return (
    <AppContext.Provider value={{ connected, lastEvent, token, setToken, subscribeRaw }}>{children}</AppContext.Provider>
  );
}

export function useApp(): AppContextValue {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error("useApp must be used within AppProvider");
  return ctx;
}
