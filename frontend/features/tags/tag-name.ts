/** A tag's stored form, as the backend saves it: lower case, words joined by underscores. */
export const tagName = (name: string) =>
  name
    .trim()
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, "_")
    .replace(/^_+|_+$/g, "");

/** A tag name's words, singular ("boarding_passes" -> ["boarding", "pass"]). */
export const tagWords = (name: string) =>
  tagName(name)
    .split("_")
    .filter(Boolean)
    .map((word) => {
      if (word.length > 4 && /(ss|x|ch|sh)es$/.test(word)) return word.slice(0, -2);
      if (word.length > 3 && word.endsWith("s") && !word.endsWith("ss")) return word.slice(0, -1);
      return word;
    });

function editDistance(a: string, b: string): number {
  let previous = Array.from({ length: b.length + 1 }, (_, j) => j);
  for (let i = 1; i <= a.length; i++) {
    const current = [i];
    for (let j = 1; j <= b.length; j++) {
      current[j] = Math.min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    }
    previous = current;
  }
  return previous[b.length];
}

/** Existing tag names close to `name`: the same words, a plural, a typo, or a shared word of 4+ letters. */
export function similarTagNames(name: string, existing: string[]): string[] {
  const words = tagWords(name);
  const key = words.join("");
  if (!key) return [];
  return existing.filter((other) => {
    const otherWords = tagWords(other);
    const otherKey = otherWords.join("");
    if (otherKey === key) return true;
    const shorter = Math.min(key.length, otherKey.length);
    const allowed = shorter >= 8 ? 2 : shorter >= 4 ? 1 : 0;
    if (allowed && editDistance(key, otherKey) <= allowed) return true;
    return otherWords.some((word) => word.length >= 4 && words.includes(word));
  });
}
