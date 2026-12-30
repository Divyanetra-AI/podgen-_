import { useCallback, useEffect, useSyncExternalStore } from 'react';

// One shared copy of everything the dashboard loads.
//
// Each section used to fetch from scratch every time it was opened and show a
// spinner until the answer came back, even for data it had shown seconds
// earlier. Here a section paints whatever is already known at once and
// refreshes it quietly in the background; only the very first load of a thing
// ever shows a placeholder. The copy is mirrored to sessionStorage so a page
// reload is instant too. It is keyed by user, limited to this tab, and cleared
// on sign-out.

export interface ResourceState<T> {
  data?: T;
  error?: string;
  /** Load is in progress (with or without data already on screen). */
  fetching: boolean;
  at: number;
}

const EMPTY: ResourceState<never> = { fetching: false, at: 0 };
const PREFIX = 'dash:';
const states = new Map<string, ResourceState<unknown>>();
const inflight = new Map<string, Promise<void>>();
// Bumped by every local edit, so a slow response that was requested before the
// edit can't put the old data back on screen.
const versions = new Map<string, number>();
const listeners = new Set<() => void>();
let userId = '';

const emit = () => listeners.forEach((l) => l());
const storageKey = (key: string) => `${PREFIX}${userId}:${key}`;

function setState(key: string, next: ResourceState<unknown>) {
  states.set(key, next);
  if (userId && next.data !== undefined && !next.fetching) {
    try {
      sessionStorage.setItem(storageKey(key), JSON.stringify({ data: next.data, at: next.at }));
    } catch {
      /* storage full or blocked: the in-memory copy still works */
    }
  }
  emit();
}

/** Restore this user's saved copies and drop anyone else's. */
export function openCache(id: string) {
  if (!id || id === userId) return;
  userId = id;
  states.clear();
  try {
    for (const k of Object.keys(sessionStorage)) {
      if (!k.startsWith(PREFIX)) continue;
      if (!k.startsWith(`${PREFIX}${id}:`)) {
        sessionStorage.removeItem(k);
        continue;
      }
      const saved = JSON.parse(sessionStorage.getItem(k) || '{}');
      states.set(k.slice(storageKey('').length), { data: saved.data, at: saved.at || 0, fetching: false });
    }
  } catch {
    /* unreadable storage: start empty */
  }
  emit();
}

export function clearCache() {
  states.clear();
  try {
    for (const k of Object.keys(sessionStorage)) if (k.startsWith(PREFIX)) sessionStorage.removeItem(k);
  } catch {
    /* ignore */
  }
  userId = '';
  emit();
}

export function peek<T>(key: string): T | undefined {
  return states.get(key)?.data as T | undefined;
}

/** Fetch now, sharing one request between everyone who asks at the same time. */
export function refresh<T>(key: string, fetcher: () => Promise<T>): Promise<void> {
  const running = inflight.get(key);
  if (running) return running;
  const startedAt = versions.get(key) ?? 0;
  const owner = userId;
  const before = states.get(key) ?? EMPTY;
  setState(key, { ...before, fetching: true });
  const run = fetcher()
    .then(
      (data): ResourceState<unknown> => ({ data, at: Date.now(), fetching: false }),
      (e): ResourceState<unknown> => ({
        ...(states.get(key) ?? EMPTY),
        fetching: false,
        error: e instanceof Error ? e.message : 'Something went wrong.',
      })
    )
    .then((next) => {
      inflight.delete(key);
      if (owner !== userId) return;
      if ((versions.get(key) ?? 0) !== startedAt) {
        // Edited while this was on its way: keep the edit, then ask again.
        setState(key, { ...(states.get(key) ?? EMPTY), fetching: false });
        return refresh(key, fetcher);
      }
      setState(key, next);
    });
  inflight.set(key, run);
  return run;
}

/** Fetch only if there is nothing recent enough to show. */
export function prefetch<T>(key: string, fetcher: () => Promise<T>, maxAgeMs = 60_000) {
  const s = states.get(key);
  if (!s || s.data === undefined || Date.now() - s.at > maxAgeMs) void refresh(key, fetcher);
}

/** Change the shared copy straight away, before the server has confirmed it. */
export function mutate<T>(key: string, change: (data: T) => T) {
  const s = states.get(key);
  if (!s || s.data === undefined) return;
  versions.set(key, (versions.get(key) ?? 0) + 1);
  setState(key, { ...s, data: change(s.data as T) });
}

const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => {
    listeners.delete(l);
  };
};

/**
 * Read a resource and keep it fresh. `loading` is true only when there is
 * nothing at all to show yet.
 */
export function useResource<T>(key: string, fetcher: () => Promise<T>, opts: { maxAgeMs?: number; enabled?: boolean } = {}) {
  const { maxAgeMs = 30_000, enabled = true } = opts;
  const state = useSyncExternalStore(subscribe, () => (states.get(key) ?? EMPTY) as ResourceState<T>);

  useEffect(() => {
    if (enabled) prefetch(key, fetcher, maxAgeMs);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, enabled]);

  const reload = useCallback(
    () => refresh(key, fetcher),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [key]
  );
  return {
    data: state.data,
    // An error only matters while there is nothing newer to show.
    error: state.fetching ? undefined : state.error,
    loading: enabled && state.data === undefined && !(state.error && !state.fetching),
    fetching: state.fetching,
    reload,
  };
}
