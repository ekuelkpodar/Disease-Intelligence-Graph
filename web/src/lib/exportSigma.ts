import type Sigma from "sigma";
import { downloadAsPNG } from "@sigma/export-image";

export async function exportSigma(renderer: Sigma, name: string) {
  await downloadAsPNG(renderer, { fileName: name, backgroundColor: "#ffffff", width: 1600, height: 1200 });
}
