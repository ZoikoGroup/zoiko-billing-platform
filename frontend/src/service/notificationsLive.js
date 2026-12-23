import { useEffect, useSyncExternalStore } from "react";
import { getAccessToken } from "./sessionStorage";
import { apiUrl } from "../config/apiBase";
import { tryRefreshToken } from "./api";
import { notificationsApi } from "./notificationsService";

/**
 * Live in-app (bell) notifications for org users.
 *
 * One shared store per tab: the top-bar bell, the toaster and the
 * notifications page all read it, so there is a single connection to
 * GET /api/notifications/stream (Server-Sent Events) however many of them
 * are mounted. The stream pushes new notifications and unread-count changes
 * (including ones made in another tab or device) as they are committed.
 *
 * Resilience: reconnects with backoff; while the stream is down the count
 * is refreshed over REST so the badge never goes stale; the stream is
 * closed while the tab is hidden and re-synced on return (the server sends
 * whatever was missed via after_id).
 */

export const NOTIFICATIONS_CHANGED_EVENT = "zoiko:notifications-changed";
const RECENT_LIMIT = 20;
const BACKOFF_MS = [1000, 2000, 5000, 10000, 20000, 30000];

let state = { unreadCount: 0, items: [], latestId: null, status: "idle", ready: false };
const listeners = new Set();
const newListeners = new Set();
let refs = 0;
let controller = null;
let reconnectTimer = null;
let failures = 0;
let started = false;

function setState(patch) {
  state = { ...state, ...patch };
  listeners.forEach((l) => l());
}

function mergeItems(incoming, existing) {
  const seen = new Set();
  const out = [];
  for (const n of [...incoming, ...existing]) {
    if (!n || seen.has(n.id)) continue;
    seen.add(n.id);
    out.push(n);
  }
  out.sort((a, b) => b.id - a.id);
  return out.slice(0, RECENT_LIMIT);
}

function applyServerState(data, { announce }) {
  const items = Array.isArray(data?.items) ? data.items : [];
  const prevLatest = state.latestId;
  const fresh = announce && prevLatest != null ? items.filter((n) => n.id > prevLatest && !n.read) : [];
  setState({
    unreadCount: Number(data?.unread_count) || 0,
    items: mergeItems(items, state.items),
    latestId: Math.max(Number(data?.latest_id) || 0, prevLatest || 0),
    ready: true,
  });
  if (fresh.length) {
    newListeners.forEach((l) => { try { l(fresh); } catch { /* listener errors stay local */ } });
  }
}

async function refreshOverRest() {
  try {
    const res = await notificationsApi.list({ limit: RECENT_LIMIT });
    const items = Array.isArray(res?.items) ? res.items : [];
    applyServerState({ items, unread_count: res?.unread_count, latest_id: items[0]?.id || 0 }, { announce: state.ready });
    // REST is authoritative for read state: replace rather than merge.
    setState({ items: items.slice(0, RECENT_LIMIT) });
  } catch { /* keep the last known state */ }
}

// Parses an SSE byte stream into {event, data} frames.
async function readFrames(body, onFrame, signal) {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  try {
    while (!signal.aborted) {
      const { value, done } = await reader.read();
      if (done) return;
      buf += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
      let idx;
      while ((idx = buf.indexOf("\n\n")) >= 0) {
        const raw = buf.slice(0, idx);
        buf = buf.slice(idx + 2);
        let event = "message";
        const data = [];
        for (const line of raw.split("\n")) {
          if (line.startsWith(":")) continue;
          if (line.startsWith("event:")) event = line.slice(6).trim();
          else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
        }
        if (data.length) {
          let parsed = null;
          try { parsed = JSON.parse(data.join("\n")); } catch { /* ignore malformed */ }
          onFrame(event, parsed);
        }
      }
    }
  } finally {
    // cancel() returns a promise that rejects with the abort reason when the stream was aborted: swallow it (it was the source of
    // "Uncaught (in promise) AbortError: signal is aborted without reason").
    try { Promise.resolve(reader.cancel()).catch(() => {}); } catch { /* already closed */ }
  }
}

function canStream() {
  return typeof fetch === "function" && typeof TextDecoder !== "undefined"
    && typeof ReadableStream !== "undefined";
}

function hidden() {
  return typeof document !== "undefined" && document.visibilityState === "hidden";
}

function scheduleReconnect(delay) {
  clearTimeout(reconnectTimer);
  reconnectTimer = setTimeout(connect, delay);
}

async function connect() {
  clearTimeout(reconnectTimer);
  if (!refs || hidden()) return;
  if (controller) controller.abort();
  const ctrl = new AbortController();
  controller = ctrl;

  if (!canStream()) {
    setState({ status: "polling" });
    await refreshOverRest();
    if (controller === ctrl) scheduleReconnect(30000);
    return;
  }

  setState({ status: state.ready ? "reconnecting" : "connecting" });
  let ended = "error";
  let authRetried = false;
  try {
    for (;;) {
      const qs = state.latestId != null ? `?after_id=${state.latestId}` : "";
      const res = await fetch(apiUrl(`/api/notifications/stream${qs}`), {
        headers: { Accept: "text/event-stream", Authorization: `Bearer ${getAccessToken() || ""}` },
        signal: ctrl.signal,
        cache: "no-store",
      });
      if (res.status === 401 && !authRetried) {
        authRetried = true;
        const r = await tryRefreshToken();
        if (r?.ok) continue;
        ended = "auth";
        break;
      }
      if (res.status === 401 || res.status === 403) { ended = "auth"; break; }
      if (!res.ok || !res.body) break;
      await readFrames(res.body, (event, data) => {
        if (event === "snapshot") {
          failures = 0;
          setState({ status: "live" });
          applyServerState(data, { announce: state.ready });
        } else if (event === "update") {
          applyServerState(data, { announce: true });
        } else if (event === "reconnect") {
          ended = "reconnect";
        }
      }, ctrl.signal);
      if (ended !== "reconnect" && !ctrl.signal.aborted) ended = "dropped";
      break;
    }
  } catch {
    ended = ctrl.signal.aborted ? "aborted" : "error";
  }
  if (controller !== ctrl || ctrl.signal.aborted) return;
  controller = null;

  if (ended === "reconnect") { scheduleReconnect(0); return; }
  if (ended === "auth") {
    // Signed out or not an org user: no live updates, nothing to retry.
    setState({ status: "offline" });
    return;
  }
  failures += 1;
  setState({ status: "reconnecting" });
  await refreshOverRest();
  scheduleReconnect(BACKOFF_MS[Math.min(failures - 1, BACKOFF_MS.length - 1)]);
}

function onVisibility() {
  if (hidden()) {
    clearTimeout(reconnectTimer);
    if (controller) { controller.abort(); controller = null; }
    setState({ status: "paused" });
  } else if (refs) {
    failures = 0;
    connect();
  }
}

function onExternalChange() {
  refreshOverRest();
}

function start() {
  refs += 1;
  if (refs > 1) return;
  started = true;
  if (typeof document !== "undefined") document.addEventListener("visibilitychange", onVisibility);
  if (typeof window !== "undefined") window.addEventListener(NOTIFICATIONS_CHANGED_EVENT, onExternalChange);
  failures = 0;
  connect();
}

function stop() {
  refs = Math.max(0, refs - 1);
  if (refs) return;
  clearTimeout(reconnectTimer);
  if (controller) { controller.abort(); controller = null; }
  if (typeof document !== "undefined") document.removeEventListener("visibilitychange", onVisibility);
  if (typeof window !== "undefined") window.removeEventListener(NOTIFICATIONS_CHANGED_EVENT, onExternalChange);
  started = false;
  state = { unreadCount: 0, items: [], latestId: null, status: "idle", ready: false };
  listeners.forEach((l) => l());
}

function subscribe(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
const getSnapshot = () => state;

/** Mark one notification read (optimistic; the server confirms over the stream). */
export async function markNotificationRead(id) {
  const target = state.items.find((n) => n.id === id);
  if (target && !target.read) {
    setState({
      items: state.items.map((n) => (n.id === id ? { ...n, read: true } : n)),
      unreadCount: Math.max(0, state.unreadCount - 1),
    });
  }
  try {
    await notificationsApi.markRead(id);
  } catch {
    if (started) refreshOverRest();
  }
}

/** Mark every notification read (optimistic). */
export async function markAllNotificationsRead() {
  setState({ items: state.items.map((n) => ({ ...n, read: true })), unreadCount: 0 });
  try {
    await notificationsApi.markAllRead();
  } catch {
    if (started) refreshOverRest();
  }
}

/** Called with the list of newly arrived notifications (not on first load). */
export function onNewNotifications(listener) {
  newListeners.add(listener);
  return () => newListeners.delete(listener);
}

/**
 * Live bell state. Pass enabled=false for roles without in-app
 * notifications: no connection is opened and the state stays empty.
 */
export function useLiveNotifications(enabled = true) {
  useEffect(() => {
    if (!enabled) return undefined;
    start();
    return stop;
  }, [enabled]);
  const snap = useSyncExternalStore(subscribe, getSnapshot, getSnapshot);
  return {
    ...snap,
    markRead: markNotificationRead,
    markAllRead: markAllNotificationsRead,
    refresh: refreshOverRest,
  };
}

// Test hook: reset module state between tests.
export function __resetLiveNotificationsForTests() {
  refs = 1;
  stop();
  failures = 0;
}
