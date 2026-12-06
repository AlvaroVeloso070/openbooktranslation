/**
 * Helpers for `pipeline_defaults` (a partial `pipeline.yaml` kept in `settings.yaml`, E12-2) and
 * the pipeline's JSON schema (`GET /api/schema/pipeline`). Paths are dotted:
 * `stages.translate.chunk_tokens`.
 *
 * `PUT /api/settings` replaces `pipeline_defaults` as a whole, so a change is made on a copy of
 * the current object ({@link setPath}, {@link unsetPath}) and the whole copy is sent.
 */
import { getT, intlLocale } from '@/i18n'

export type Json = { [key: string]: unknown }

const isObject = (value: unknown): value is Json => typeof value === 'object' && value !== null && !Array.isArray(value)

/** The value at `path`, or `undefined`. */
export function getPath(data: unknown, path: string): unknown {
  let node: unknown = data
  for (const key of path.split('.')) {
    if (!isObject(node)) return undefined
    node = node[key]
  }
  return node
}

/** A copy of `data` with `path` set to `value` (missing objects on the way are created). */
export function setPath(data: Json, path: string, value: unknown): Json {
  const [head, ...rest] = path.split('.')
  if (rest.length === 0) return { ...data, [head]: value }
  const child = isObject(data[head]) ? (data[head] as Json) : {}
  return { ...data, [head]: setPath(child, rest.join('.'), value) }
}

/** A copy of `data` without `path`; objects left empty are dropped too. */
export function unsetPath(data: Json, path: string): Json {
  const [head, ...rest] = path.split('.')
  if (!(head in data)) return data
  const copy = { ...data }
  if (rest.length === 0) {
    delete copy[head]
    return copy
  }
  if (!isObject(data[head])) return data
  const child = unsetPath(data[head] as Json, rest.join('.'))
  if (Object.keys(child).length === 0) delete copy[head]
  else copy[head] = child
  return copy
}

/** `over` merged into `base` (objects recursively; anything else replaces). */
export function mergeDeep(base: Json, over: Json): Json {
  const out: Json = { ...base }
  for (const [key, value] of Object.entries(over)) {
    out[key] = isObject(value) && isObject(out[key]) ? mergeDeep(out[key] as Json, value) : value
  }
  return out
}

/** What the schema says about one field. */
export interface SchemaField {
  type?: string
  minimum?: number
  maximum?: number
  enum?: unknown[]
  default?: unknown
}

function resolve(schema: Json, node: unknown): Json | null {
  if (!isObject(node)) return null
  const ref = node.$ref
  if (typeof ref === 'string' && ref.startsWith('#/')) {
    return resolve(schema, getPath(schema, ref.slice(2).replaceAll('/', '.')))
  }
  // Pydantic writes `Optional[X]` as anyOf [X, null]: take the first non-null branch.
  if (Array.isArray(node.anyOf)) {
    const branch = node.anyOf.find((b) => isObject(b) && b.type !== 'null')
    return branch ? { ...resolve(schema, branch), ...node, anyOf: undefined } : node
  }
  return node
}

/** The schema of the field at `path` (following `$ref`s), or `null` when the schema has none. */
export function schemaField(schema: Json | null, path: string): SchemaField | null {
  if (!schema) return null
  let node: Json | null = schema
  for (const key of path.split('.')) {
    node = resolve(schema, node)
    const properties: unknown = node?.properties
    if (!isObject(properties)) return null
    node = resolve(schema, properties[key])
    if (!node) return null
  }
  const { type, minimum, maximum, default: fallback } = node
  return {
    type: typeof type === 'string' ? type : undefined,
    minimum: typeof minimum === 'number' ? minimum : undefined,
    maximum: typeof maximum === 'number' ? maximum : undefined,
    enum: Array.isArray(node.enum) ? node.enum : undefined,
    default: fallback,
  }
}

/** Why `value` does not fit `field` (a whole number within the bounds), or `null` when it does. */
export function numberProblem(value: string, field: SchemaField | null, fallback: { min: number; max: number }): string | null {
  const min = field?.minimum ?? fallback.min
  const max = field?.maximum ?? fallback.max
  const n = Number(value)
  const t = getT().lib.number
  if (value.trim() === '' || !Number.isFinite(n)) return t.enter
  if ((field?.type ?? 'integer') === 'integer' && !Number.isInteger(n)) return t.whole
  if (n < min || n > max) return t.range(min.toLocaleString(intlLocale()), max.toLocaleString(intlLocale()))
  return null
}
