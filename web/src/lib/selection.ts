// Linked selection across views. Two small stores, both keyed by stable identifiers (CURIEs or layer keys), never
// by row position:
//   pins    entities the reader pinned in any view; kept in localStorage as versioned JSON, highlighted wherever
//           the same identifier is drawn, and exportable (the tray in components/PinTray.tsx)
//   linked  the layer currently pointed at, so two views of the same entity (fingerprint, layer stack) highlight together
// Selection events follow one contract: { v, entityType, entityIds, sourceView }.
import { useSyncExternalStore } from "react";
import { pageOf, type EntityPage } from "./router";

export interface Pin { id: string; name: string; entityType: EntityPage; sourceView: string }
export interface SelectionEvent { v: 1; entityType: EntityPage; entityIds: string[]; sourceView: string }
interface Stored { v: 1; pins: Pin[] }

const KEY = "dig-pins";
export const MAX_PINS = 30;
const subs = new Set<() => void>();
let pins: Pin[] = read();

function read(): Pin[] {
  try {
    const s = JSON.parse(localStorage.getItem(KEY) ?? "null") as Stored | null;
    return s && s.v === 1 && Array.isArray(s.pins) ? s.pins.filter((p) => typeof p.id === "string" && typeof p.name === "string") : [];
  } catch { return []; }
}
function commit(next: Pin[]) {
  pins = next;
  try { localStorage.setItem(KEY, JSON.stringify({ v: 1, pins } satisfies Stored)); } catch { /* storage full or blocked: keep it in memory */ }
  subs.forEach((f) => f());
}
const subscribe = (f: () => void) => { subs.add(f); return () => { subs.delete(f); }; };

export const usePins = () => useSyncExternalStore(subscribe, () => pins);
export const isPinned = (id: string) => pins.some((p) => p.id === id);
/** Pin or unpin one entity. Returns false when the tray is full. */
export function togglePin(id: string, name: string, sourceView: string): boolean {
  if (isPinned(id)) { commit(pins.filter((p) => p.id !== id)); return true; }
  if (pins.length >= MAX_PINS) return false;
  commit([...pins, { id, name, entityType: pageOf(id), sourceView }]);
  return true;
}
export const clearPins = () => commit([]);

/** The pins as selection events, one per entity type (what the export writes). */
export function pinEvents(list: Pin[] = pins): SelectionEvent[] {
  const types = [...new Set(list.map((p) => p.entityType))];
  return types.map((t) => ({ v: 1 as const, entityType: t, entityIds: list.filter((p) => p.entityType === t).map((p) => p.id), sourceView: "pins" }));
}

// ---- linked layer hover
const lsubs = new Set<() => void>();
let linked: string | null = null;
export function linkLayer(key: string | null) { if (key !== linked) { linked = key; lsubs.forEach((f) => f()); } }
export const useLinkedLayer = () => useSyncExternalStore((f) => { lsubs.add(f); return () => { lsubs.delete(f); }; }, () => linked);
