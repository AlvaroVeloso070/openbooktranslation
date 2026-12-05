import { describe, expect, it } from 'vitest'
import { isAbsolutePath } from './paths'

describe('isAbsolutePath', () => {
  it.each(['/usr/local/bin/claude', '~/bin/codex', '~', 'C:\\Users\\me\\AppData\\Roaming\\npm', 'd:/tools', '\\\\server\\share\\gemini.cmd'])(
    'accepts %s',
    (path) => expect(isAbsolutePath(path)).toBe(true),
  )

  it.each(['claude', 'bin/claude', './claude', '~user/bin', 'C:tools'])('refuses %s', (path) => expect(isAbsolutePath(path)).toBe(false))
})
