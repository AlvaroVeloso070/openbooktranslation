/**
 * A small deterministic random number generator (FNV-1a hash of the seed, then a murmur-style
 * mix): the same seed always gives the same sequence of numbers in [0, 1). Generated covers use
 * it so a book always looks the same.
 */
export function seeded(seed: string): () => number {
  let h = 2166136261
  for (const c of seed) h = Math.imul(h ^ c.charCodeAt(0), 16777619)
  return () => {
    h = Math.imul(h ^ (h >>> 15), 2246822507)
    h = Math.imul(h ^ (h >>> 13), 3266489909)
    h ^= h >>> 16
    return (h >>> 0) / 4294967296
  }
}
