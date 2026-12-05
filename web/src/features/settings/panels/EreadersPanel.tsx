import { NotWiredYet } from '../parts'

// TODO(E12-2): the E-readers panel (prototype: features/settings/SettingsDialog.tsx `Ereaders`),
// which fills `pipeline_defaults.output.ereader`. Wire it once `GET/PUT /api/settings` is in
// openapi.json; until then it shows no values.
export function EreadersPanel() {
  return (
    <NotWiredYet
      summary="What EPUB exports are prepared for (any reading app, Kindle or Kobo) and the page numbers they carry."
      endpoints={['GET/PUT /api/settings (pipeline_defaults.output.ereader)']}
    />
  )
}
