// In-memory hand-off of the sandbox result to the Map overlay. Lives only in this page session's JavaScript memory:
// never written to storage, the URL or the network, and gone on reload.
let result: { label: string; z: Map<string, number> } | null = null;
const subs = new Set<() => void>();
export const getSandboxOverlay = () => result;
export function setSandboxOverlay(r: { label: string; z: Map<string, number> } | null) { result = r; subs.forEach((f) => f()); }
export function onSandboxOverlay(f: () => void) { subs.add(f); return () => { subs.delete(f); }; }
