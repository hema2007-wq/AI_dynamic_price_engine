import { useEffect, useRef, useState } from "react";
import { wsUrl } from "./api";

export interface StreamEvent {
  type: "cycle_result" | "replay_tick" | "proposal_decided" | string;
  sku_id?: number;
  proposal_id?: number;
  date?: string;
  status?: string;
  final_price?: number;
  sku_count?: number;
}

// FR-16: live streaming channel. Reconnects with backoff so a demo isn't
// derailed by a single dropped connection (e.g. a free-tier host's proxy
// idling the socket) -- the rest of the dashboard still works via plain
// polling/refetch if the socket never comes back.
export function useEvents(onEvent: (event: StreamEvent) => void) {
  const [connected, setConnected] = useState(false);
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;

  useEffect(() => {
    let socket: WebSocket | null = null;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;
    let cancelled = false;

    function connect() {
      if (cancelled) return;
      socket = new WebSocket(wsUrl());
      socket.onopen = () => setConnected(true);
      socket.onclose = () => {
        setConnected(false);
        if (!cancelled) retryTimer = setTimeout(connect, 3000);
      };
      socket.onerror = () => socket?.close();
      socket.onmessage = (msg) => {
        try {
          onEventRef.current(JSON.parse(msg.data));
        } catch {
          // ignore malformed frame
        }
      };
    }

    connect();
    return () => {
      cancelled = true;
      if (retryTimer) clearTimeout(retryTimer);
      socket?.close();
    };
  }, []);

  return { connected };
}
