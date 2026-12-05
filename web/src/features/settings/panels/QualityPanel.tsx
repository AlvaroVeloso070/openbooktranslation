import { NotWiredYet } from '../parts'

// TODO(E12-2): the Quality checks panel (prototype: features/settings/SettingsDialog.tsx
// `Quality`). Wire it once `GET/PUT /api/settings` is in openapi.json; until then it shows no values.
export function QualityPanel() {
  return (
    <NotWiredYet
      summary="Whether new books are read first for names and style, checked chapter by chapter, and corrected by a second pass."
      endpoints={['GET/PUT /api/settings (pipeline_defaults)']}
    />
  )
}
