/** Client-side detection of a pasted, finished script (mirrors reelforge/llm/fullscript.py). */

const MARKER = /^\s*[[(]?\s*(scene|shot)\b/i;
const TIME = String.raw`(?:\d{1,2}:)?\d{1,2}:\d{2}(?:\.\d+)?`;
const STAMP = new RegExp(String.raw`^\s*[[(]?\s*${TIME}(?:\s*[-–—>]+\s*${TIME})?\s*[\])]?\s*(?:[:\-–—]\s*|\s+|$)`);

export interface ScriptSignal {
  likely: boolean;
  strong: boolean; // explicit [Scene] / timestamp markers: safe to switch automatically
  reason: string;
  structure: "markers" | "timestamps" | "paragraphs" | "sentences";
}

export function detectFullScript(text: string): ScriptSignal {
  const t = (text ?? "").trim();
  const none: ScriptSignal = { likely: false, strong: false, reason: "", structure: "sentences" };
  if (!t) return none;
  const lines = t.split(/\r?\n/);
  const markers = lines.filter((l) => MARKER.test(l)).length;
  const stamps = lines.filter((l) => STAMP.test(l)).length;
  const paragraphs = t.split(/\n\s*\n/).filter((p) => p.trim()).length;
  const words = t.split(/\s+/).length;
  if (markers >= 2) return { likely: true, strong: true, reason: `${markers} scene markers found`, structure: "markers" };
  if (stamps >= 2) return { likely: true, strong: true, reason: `${stamps} timestamps found`, structure: "timestamps" };
  if (paragraphs >= 3) return { likely: true, strong: false, reason: `${paragraphs} paragraphs pasted`, structure: "paragraphs" };
  if (words >= 90) return { likely: true, strong: false, reason: `${words} words pasted`, structure: "sentences" };
  return none;
}

export const STRUCTURE_LABEL: Record<ScriptSignal["structure"], string> = {
  markers: "split at your [Scene] markers",
  timestamps: "split at your timestamps (they also set each scene's length)",
  paragraphs: "one scene per paragraph (tiny ones merged, long ones split at sentence ends)",
  sentences: "balanced groups of sentences",
};
