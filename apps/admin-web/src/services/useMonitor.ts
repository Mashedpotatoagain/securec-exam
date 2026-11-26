/**
 * Live monitoring data for one examination.
 *
 * The socket delivers a snapshot and then deltas. REST fills two gaps: the
 * socket never lists students who have not joined, and while the socket is
 * down the table is kept current by polling.
 */
import type { MonitorRow } from '@securec/shared-types';
import { useCallback, useEffect, useReducer, useRef, useState } from 'react';
import { initialMonitorState, monitorReducer, type MonitorState } from '../lib/monitorState';
import { backend } from './api';
import { socketUrl } from './config';
import { MonitorSocket, type SocketStatus } from './monitorSocket';
import { api, tokens } from './session';

/** While the socket is down, the table and counters are fetched this often. */
export const POLL_INTERVAL_MS = 5_000;
/** While the socket is live, REST is still consulted now and then for students who have not joined. */
export const RESYNC_INTERVAL_MS = 60_000;
const PAGE_SIZE = 500;
const OVERVIEW_THROTTLE_MS = 3_000;

export interface MonitorFeed {
  state: MonitorState;
  socketStatus: SocketStatus;
  /** True when data is coming from REST polling rather than the socket. */
  polling: boolean;
  /** The most recent REST failure, cleared by the next success. */
  error: unknown;
  /** Local time of the last successful update from either source. */
  updatedAt: number | null;
  reconnect: () => void;
  refresh: () => void;
  clearAlerts: () => void;
}

async function loadTable(examId: string, signal: AbortSignal): Promise<MonitorRow[]> {
  const first = await backend.monitorPage(examId, 1, PAGE_SIZE, signal);
  const rows = [...first.items];
  for (let page = 2; rows.length < first.total && page <= 20; page += 1) {
    const next = await backend.monitorPage(examId, page, PAGE_SIZE, signal);
    if (next.items.length === 0) break;
    rows.push(...next.items);
  }
  return rows;
}

/**
 * @param groupScoped The caller is limited to one group. The socket's
 *   `overview` messages carry whole-examination counters, so for such a caller
 *   they are ignored and the group's counters are fetched over REST instead.
 */
export function useMonitor(examId: string, groupScoped: boolean): MonitorFeed {
  const [state, dispatch] = useReducer(monitorReducer, initialMonitorState);
  const [socketStatus, setSocketStatus] = useState<SocketStatus>('connecting');
  const [error, setError] = useState<unknown>(null);
  const [updatedAt, setUpdatedAt] = useState<number | null>(null);
  const [refreshToken, setRefreshToken] = useState(0);
  const socketRef = useRef<MonitorSocket | null>(null);
  const live = socketStatus === 'live';

  // ----- socket -------------------------------------------------------------
  useEffect(() => {
    let overviewTimer: number | undefined;
    const controller = new AbortController();

    const fetchOverviewSoon = () => {
      if (overviewTimer !== undefined) return;
      overviewTimer = window.setTimeout(() => {
        overviewTimer = undefined;
        backend.overview(examId, controller.signal).then(
          (overview) => dispatch({ type: 'overview', counts: overview.counts, serverTime: overview.server_time }),
          () => undefined,
        );
      }, OVERVIEW_THROTTLE_MS);
    };

    const socket = new MonitorSocket({
      url: socketUrl(`/ws/monitor/${examId}`),
      getToken: () => tokens.getAccessToken(),
      refreshToken: () => api.refresh(),
      onTokenChange: (listener) => tokens.subscribe(listener),
      onStatus: setSocketStatus,
      onMessage: (message) => {
        dispatch({ type: 'socket', message, receivedAt: new Date().toISOString(), ignoreCounts: groupScoped });
        setUpdatedAt(Date.now());
        if (groupScoped && (message.type === 'overview' || message.type === 'sessions')) fetchOverviewSoon();
      },
    });
    socketRef.current = socket;
    socket.start();
    return () => {
      controller.abort();
      window.clearTimeout(overviewTimer);
      socket.stop();
      socketRef.current = null;
    };
  }, [examId, groupScoped]);

  // ----- REST: first load, fallback polling, periodic resync -----------------
  useEffect(() => {
    const controller = new AbortController();
    let running = false;

    const tick = async () => {
      if (running) return;
      running = true;
      try {
        const [rows, overview] = await Promise.all([loadTable(examId, controller.signal), backend.overview(examId, controller.signal)]);
        if (controller.signal.aborted) return;
        dispatch({ type: 'table', rows });
        dispatch({ type: 'overview', counts: overview.counts, serverTime: overview.server_time, examStatus: overview.exam_status });
        setError(null);
        setUpdatedAt(Date.now());
      } catch (reason) {
        if (!controller.signal.aborted) setError(reason);
      } finally {
        running = false;
      }
    };

    void tick();
    const timer = window.setInterval(() => void tick(), live ? RESYNC_INTERVAL_MS : POLL_INTERVAL_MS);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [examId, live, refreshToken]);

  const reconnect = useCallback(() => socketRef.current?.reconnectNow(), []);
  const refresh = useCallback(() => setRefreshToken((value) => value + 1), []);
  const clearAlerts = useCallback(() => dispatch({ type: 'clearAlerts' }), []);

  return { state, socketStatus, polling: !live, error, updatedAt, reconnect, refresh, clearAlerts };
}
