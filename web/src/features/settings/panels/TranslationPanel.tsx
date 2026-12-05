import { NotWiredYet } from '../parts'

// TODO(E12-2): the Translation defaults panel (prototype: features/settings/SettingsDialog.tsx
// `Translation`). Wire it once `GET/PUT /api/settings` is in openapi.json; until then it shows no values.
export function TranslationPanel() {
  return (
    <NotWiredYet
      summary="The target language, engine and model, effort, parallel requests, approach and chunk sizes that new books start with."
      endpoints={['GET/PUT /api/settings (pipeline_defaults)']}
    />
  )
}
