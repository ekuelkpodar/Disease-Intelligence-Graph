// Page-side client for netlab.worker.ts. One worker per page load, initialised with the interactome on first use.
import { interactome } from "./data";

let worker: Worker | null = null;
let ready: Promise<Worker> | null = null;
let seq = 0;

function get(): Promise<Worker> {
  ready ??= interactome().then((I) => new Promise<Worker>((resolve) => {
    worker = new Worker(new URL("./netlab.worker.ts", import.meta.url), { type: "module" });
    worker.onmessage = (e) => { if (e.data.type === "ready") resolve(worker!); };
    worker.postMessage({ type: "init", edges: I.edges, n: I.ids.length });
  }));
  return ready;
}

function call<T>(msg: Record<string, unknown>): Promise<T> {
  return get().then((w) => new Promise<T>((resolve) => {
    const id = ++seq;
    const on = (e: MessageEvent) => { if (e.data.type === "result" && e.data.id === id) { w.removeEventListener("message", on); resolve(e.data.result); } };
    w.addEventListener("message", on);
    w.postMessage({ ...msg, id });
  }));
}

export interface ModuleResult { n: number; lcc: number; lccRandom: number; z: number | null; p: number; nPerm: number }
export const moduleTest = (set: number[], nPerm = 200, seed = 20261202) => call<ModuleResult>({ type: "module", set, nPerm, seed });

export interface SandboxResult {
  module: ModuleResult | null;
  endo: [string, number, number][];                 // key, d_c, z
  diseases: [number, number, number, number][];     // index, d_c, z, shared genes
}
export const sandbox = (set: number[], endo: Record<string, number[]>, diseases: number[][], nPerm = 100, seed = 20261202) =>
  call<SandboxResult>({ type: "sandbox", set, endo, diseases, nPerm, seed });
