// The trail of recently visited entities (sessionStorage), shown as breadcrumbs under the header so
// navigation feels like a browser history you can see.
import { useEffect, useState } from "react";

export interface Crumb { id: string; name: string }
const KEY = "dig-trail";
const MAX = 6;
const listeners = new Set<() => void>();

export function readTrail(): Crumb[] {
  try { return JSON.parse(sessionStorage.getItem(KEY) ?? "[]"); } catch { return []; }
}

export function visit(c: Crumb) {
  const t = readTrail().filter((x) => x.id !== c.id);
  t.push(c);
  sessionStorage.setItem(KEY, JSON.stringify(t.slice(-MAX)));
  listeners.forEach((f) => f());
}

export function useTrail(): Crumb[] {
  const [t, setT] = useState(readTrail);
  useEffect(() => {
    const f = () => setT(readTrail());
    listeners.add(f);
    return () => { listeners.delete(f); };
  }, []);
  return t;
}
