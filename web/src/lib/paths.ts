/** File system paths typed by the user (the server checks them too). */

/** `/usr/…`, `~/…`, `C:\…` or `\\server\…`. */
export function isAbsolutePath(path: string): boolean {
  return /^(\/|~(\/|$)|[A-Za-z]:[\\/]|\\\\)/.test(path)
}
