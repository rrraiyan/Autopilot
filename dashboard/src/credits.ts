// The picture credits inside an explainer's description, kept right when a scene's picture is swapped. The engine writes the
// lists (autopilot.swap.credits); this only puts them in the place of the ones they replace, and never loses a credit someone typed.

const LIMIT = 5000;  // YouTube's longest description
const BLOCK = /^Footage[^\n]*:\n(?:[^\n]+(?:\n|$))*/m;

const lines = (s: string): string => s.replace(/\r\n?/g, "\n");

/** How long the credits may be, so that the description around them still fits. */
export const creditsRoom = (description: string): number => Math.max(200, LIMIT - lines(description).length + (BLOCK.exec(lines(description))?.[0].trimEnd().length ?? -2));

/** The description with the credits `from` replaced by `to`. When someone has edited them by hand, their text stays and only the
 *  missing lines are added. */
export function recredit(description: string, from: string, to: string): string {
  if (from === to) return description;
  description = lines(description);
  const at = from ? description.indexOf(from) : -1;
  // whole lines only: a list that merely starts the same way is one edited by hand
  if (at >= 0 && (at === 0 || description[at - 1] === "\n") && ["\n", undefined].includes(description[at + from.length])) {
    const left = description.slice(0, at), right = description.slice(at + from.length);
    if (to) return left + to + right;
    return (left.replace(/(^|\n)Footage[^\n]*:\n$/, "$1").trimEnd() + right).trim();
  }
  const have = new Set(description.split("\n").map((l) => l.trim()));
  const missing = to.split("\n").filter((l) => l.trim() && !/^Footage.*:$/.test(l) && !have.has(l.trim()));
  if (!missing.length) return description;
  const block = BLOCK.exec(description);
  if (!block) return `${description.trimEnd()}\n\nFootage:\n${missing.join("\n")}`.trimStart();
  const end = block.index + block[0].trimEnd().length;
  return `${description.slice(0, end)}\n${missing.join("\n")}${description.slice(end)}`;
}
