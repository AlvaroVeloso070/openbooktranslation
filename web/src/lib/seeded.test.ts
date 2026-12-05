import { describe, expect, it } from 'vitest'
import { seeded } from './seeded'

describe('seeded', () => {
  it('repeats the same sequence for the same seed, in [0, 1)', () => {
    const a = seeded('three-fables')
    const b = seeded('three-fables')
    const values = Array.from({ length: 20 }, () => a())
    expect(values).toEqual(Array.from({ length: 20 }, () => b()))
    expect(values.every((v) => v >= 0 && v < 1)).toBe(true)
  })

  it('differs between seeds', () => {
    expect(seeded('a')()).not.toBe(seeded('b')())
  })
})
