// PNG export for HTML/SVG panels (html-to-image) and SVG export for SVG charts. WebGL (Sigma) views use
// exportSigma.ts so the sigma exporter only loads with those views.
import { downloadText } from "./csv";

function download(dataUrl: string, name: string) {
  const a = document.createElement("a");
  a.href = dataUrl;
  a.download = `${name}.png`;
  a.click();
}

export async function exportNode(node: HTMLElement, name: string) {
  const { toPng } = await import("html-to-image");
  const url = await toPng(node, {
    pixelRatio: 2, backgroundColor: "#ffffff", cacheBust: true,
    filter: (el) => !(el instanceof HTMLElement && el.dataset.noexport === "1"),
  });
  download(url, name);
}

/** Serialise the first <svg> inside `node`, with a white background and the research-tool note. */
export function exportSvg(node: HTMLElement, name: string) {
  const svg = node.querySelector("svg");
  if (!svg) return;
  const clone = svg.cloneNode(true) as SVGSVGElement;
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  clone.insertAdjacentHTML("afterbegin", '<rect width="100%" height="100%" fill="#ffffff"/>');
  const note = document.createElementNS("http://www.w3.org/2000/svg", "desc");
  note.textContent = "Disease Intelligence Graph - research tool, not for clinical decision-making";
  clone.prepend(note);
  downloadText(new XMLSerializer().serializeToString(clone), `${name}.svg`, "image/svg+xml");
}
