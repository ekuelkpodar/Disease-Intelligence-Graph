// Mol* canvas for one mmCIF file. The plugin is used without its own UI (no second React tree, no stylesheet):
// one WebGL canvas, default cartoon preset, drag to rotate, scroll to zoom. Loaded as its own chunk.
import { PluginContext } from "molstar/lib/mol-plugin/context";
import { DefaultPluginSpec } from "molstar/lib/mol-plugin/spec";
import { useEffect, useRef, useState } from "react";

export default function MolViewer({ url, label }: { url: string; label: string }) {
  const host = useRef<HTMLDivElement>(null);
  const plugin = useRef<PluginContext | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [msg, setMsg] = useState("");

  useEffect(() => {
    let live = true;
    const el = host.current!;
    (async () => {
      try {
        setState("loading");
        if (!plugin.current) {
          const p = new PluginContext(DefaultPluginSpec());
          await p.init();
          if (!(await p.mountAsync(el))) throw new Error("WebGL is not available in this browser");
          plugin.current = p;
        }
        const p = plugin.current;
        await p.clear();
        const data = await p.builders.data.download({ url, isBinary: false }, { state: { isGhost: true } });
        const traj = await p.builders.structure.parseTrajectory(data, "mmcif");
        await p.builders.structure.hierarchy.applyPreset(traj, "default");
        if (live) setState("ready");
      } catch (e) {
        if (live) { setMsg(String(e instanceof Error ? e.message : e)); setState("error"); }
      }
    })();
    return () => { live = false; };
  }, [url]);
  useEffect(() => () => { plugin.current?.dispose(); plugin.current = null; }, []);

  return (
    <div className="relative h-[460px] w-full overflow-hidden rounded-lg border border-line bg-white" data-testid="mol-viewer" data-state={state}>
      <div ref={host} role="img" aria-label={`${label}. Drag to rotate, scroll to zoom.`} className="absolute inset-0" />
      {state === "loading" && <div role="status" className="skeleton absolute inset-0 flex items-center justify-center text-sm text-ink2">Loading the structure…</div>}
      {state === "error" && <div role="alert" className="absolute inset-0 flex items-center justify-center bg-white p-6 text-center text-sm text-red-900">
        The structure file could not be loaded or drawn ({msg}).</div>}
      {state === "ready" && <button type="button" onClick={() => plugin.current?.managers.camera.reset()}
        className="absolute right-2 top-2 rounded-full border border-line bg-white/90 px-2.5 py-1 text-xs shadow-sm hover:border-accent hover:text-accent">Reset view</button>}
    </div>
  );
}
