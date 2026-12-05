import { NotWiredYet } from '../parts'

// TODO(E12-2): the Advanced panel (prototype: features/settings/SettingsDialog.tsx `Advanced`):
// data folder, address and log level, read-only where E12 says so. Wire it once
// `GET/PUT /api/settings` is in openapi.json; until then it shows no values.
export function AdvancedPanel() {
  return <NotWiredYet summary="The library folder, the server address and how much the log records." endpoints={['GET/PUT /api/settings']} />
}
