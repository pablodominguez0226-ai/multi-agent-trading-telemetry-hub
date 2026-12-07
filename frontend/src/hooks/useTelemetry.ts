import { useCallback, useEffect, useRef, useState } from 'react';
import type {
  BotId,
  ControlAction,
  ControlResponse,
  HubSnapshot,
  OrchestratorCommandType,
} from '../types';

const TOKEN_STORAGE_KEY = 'trading_hub_3d_api_token';

export type WsStatus = 'connecting' | 'connected' | 'reconnecting';

export function useTelemetry() {
  const [snapshot, setSnapshot] = useState<HubSnapshot | null>(null);
  const [wsStatus, setWsStatus] = useState<WsStatus>('connecting');
  const [apiToken, setApiTokenState] = useState<string>(() => localStorage.getItem(TOKEN_STORAGE_KEY) || '');
  const [lastError, setLastError] = useState<string | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const retryTimerRef = useRef<number | null>(null);

  const setApiToken = useCallback((token: string) => {
    setApiTokenState(token);
    if (token.trim()) {
      localStorage.setItem(TOKEN_STORAGE_KEY, token.trim());
    } else {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  }, []);

  useEffect(() => {
    let unmounted = false;

    const fetchInitialSnapshot = async () => {
      try {
        const res = await fetch('/api/snapshot');
        if (res.ok && !unmounted) {
          const data: HubSnapshot = await res.json();
          setSnapshot(data);
        }
      } catch {
        // Fallback handled by WebSocket loop
      }
    };

    const connectWs = () => {
      if (unmounted) return;
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const wsUrl = `${proto}//${window.location.host}/ws/telemetry`;
      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;

      ws.onopen = () => {
        if (!unmounted) {
          setWsStatus('connected');
          setLastError(null);
        }
      };

      ws.onmessage = (event) => {
        if (unmounted) return;
        try {
          const data: HubSnapshot = JSON.parse(event.data);
          setSnapshot(data);
        } catch {
          // Ignore malformed frame
        }
      };

      ws.onerror = () => {
        if (!unmounted) {
          setWsStatus('reconnecting');
        }
      };

      ws.onclose = () => {
        if (unmounted) return;
        setWsStatus('reconnecting');
        retryTimerRef.current = window.setTimeout(connectWs, 2000);
      };
    };

    fetchInitialSnapshot();
    connectWs();

    const pingId = window.setInterval(() => {
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send('ping');
      }
    }, 15000);

    return () => {
      unmounted = true;
      window.clearInterval(pingId);
      if (retryTimerRef.current !== null) {
        window.clearTimeout(retryTimerRef.current);
      }
      wsRef.current?.close();
    };
  }, []);

  const sendControlAction = useCallback(
    async (bot: BotId, action: ControlAction): Promise<ControlResponse> => {
      const token = apiToken.trim();
      if (!token) {
        throw new Error('Configura HUB_API_TOKEN en la barra superior antes de ejecutar comandos.');
      }

      const res = await fetch(`/api/control/${bot}/${action}`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-API-Token': token,
        },
      });

      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        const detail = typeof body?.detail === 'string' ? body.detail : `HTTP ${res.status}`;
        throw new Error(detail);
      }

      // Immediately refresh REST snapshot for snappy UI feedback
      try {
        const snapRes = await fetch('/api/snapshot');
        if (snapRes.ok) {
          setSnapshot(await snapRes.json());
        }
      } catch {
        // WS will update within 1.5s anyway
      }

      return body as ControlResponse;
    },
    [apiToken]
  );

  const sendOrchestratorCommand = useCallback(
    async (
      command: OrchestratorCommandType,
      opts?: {
        engine?: string;
        fingerprint?: string;
        anomaly_id?: number;
        reason?: string;
      }
    ): Promise<{ ok: boolean; action: string; message: string }> => {
      const token = apiToken.trim();
      if (!token) {
        throw new Error('Configura HUB_API_TOKEN en la barra superior antes de ejecutar comandos.');
      }

      const res = await fetch('/api/orchestrator/command', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-API-Token': token,
        },
        body: JSON.stringify({
          command,
          ...(opts ?? {}),
        }),
      });

      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        const detail = typeof body?.detail === 'string' ? body.detail : `HTTP ${res.status}`;
        throw new Error(detail);
      }

      try {
        const snapRes = await fetch('/api/snapshot');
        if (snapRes.ok) {
          setSnapshot(await snapRes.json());
        }
      } catch {
        // WS will refresh within 1.5s
      }

      return body as { ok: boolean; action: string; message: string };
    },
    [apiToken]
  );

  return {
    snapshot,
    wsStatus,
    apiToken,
    setApiToken,
    lastError,
    sendControlAction,
    sendOrchestratorCommand,
  };
}
