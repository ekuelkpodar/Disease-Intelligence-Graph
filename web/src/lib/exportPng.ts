// "Export PNG" for HTML/SVG/canvas panels via html-to-image. WebGL (Sigma) views use
// exportSigma.ts so the sigma exporter only loads with those views.
import { toPng } from "html-to-image";

function download(dataUrl: string, name: string) {
  const a = document.createElement("a");
  a.href = dataUrl;
  a.download = `${name}.png`;
  a.click();
}

export async function exportNode(node: HTMLElement, name: string) {
  const url = await toPng(node, {
    pixelRatio: 2, backgroundColor: "#ffffff", cacheBust: true,
    filter: (el) => !(el instanceof HTMLElement && el.dataset.noexport === "1"),
  });
  download(url, name);
}
