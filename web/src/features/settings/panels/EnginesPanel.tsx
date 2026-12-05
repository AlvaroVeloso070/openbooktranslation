import { NotWiredYet } from '../parts'

// TODO(E12-1, E12-3): the Engines panel (prototype: features/settings/SettingsDialog.tsx `Engines`
// and ApiKeyField.tsx): status from health, setup steps, default model, the API key and the
// Ollama host. Wire it once E12's endpoints are in openapi.json; until then it shows no values.
export function EnginesPanel() {
  return (
    <NotWiredYet
      summary="Each engine's status and setup steps, its default model, the Anthropic API key (kept in the system keychain) and the Ollama server."
      endpoints={['GET /api/engines/{id}/models', 'GET /api/engines/anthropic-api/credential', 'PUT/DELETE /api/engines/anthropic-api/key']}
    />
  )
}
