/**
 * Client-side env access in one place.
 *
 * Next.js inlines `process.env.NEXT_PUBLIC_*` at build time when referenced
 * with dot notation, so the direct access below is intentional. Keeping it in
 * a helper also lets tests stub the value with `vi.stubEnv`.
 */

export function getDemoApiUrl(): string | null {
  const raw = process.env.NEXT_PUBLIC_DEMO_API_URL;
  if (typeof raw !== "string") return null;
  const trimmed = raw.trim();
  return trimmed.length > 0 ? trimmed : null;
}
