import { useCallback, useEffect, useState } from "react";
import { ROOMS } from "../config/rooms";

export function useRoomTelemetry() {
  const [roomsData, setRoomsData] = useState({
    btc: null,
    synth: null,
    gold: null,
  });
  const [lastSyncMs, setLastSyncMs] = useState(0);

  const fetchAll = useCallback(async () => {
    const entries = await Promise.all(
      Object.values(ROOMS).map(async (room) => {
        try {
          const res = await fetch(room.endpoint, { cache: "no-store" });
          if (!res.ok) throw new Error(`HTTP ${res.status}`);
          const json = await res.json();
          return [room.id, json];
        } catch (err) {
          return [
            room.id,
            {
              room: room.id,
              title: room.title,
              system_status: "PAUSED",
              price: 0,
              error: err.message,
              metrics: {},
              agents: [],
              operations: [],
              radar: [],
            },
          ];
        }
      })
    );

    setRoomsData((prev) => {
      const next = { ...prev };
      for (const [id, payload] of entries) {
        next[id] = payload;
      }
      return next;
    });
    setLastSyncMs(Date.now());
  }, []);

  useEffect(() => {
    fetchAll();
    const timer = setInterval(fetchAll, 2500);
    return () => clearInterval(timer);
  }, [fetchAll]);

  return { roomsData, lastSyncMs, refresh: fetchAll };
}
