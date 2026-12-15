/** The settings window's panels, in a chunk of their own: they load when the window first opens. */
import type { ComponentType } from 'react'
import type { SettingsSection } from '@/stores/ui'
import { AboutPanel } from './panels/AboutPanel'
import { AdvancedPanel } from './panels/AdvancedPanel'
import { AppearancePanel } from './panels/AppearancePanel'
import { EnginesPanel } from './panels/EnginesPanel'
import { EreadersPanel } from './panels/EreadersPanel'
import { ModelsPanel } from './panels/ModelsPanel'
import { QualityPanel } from './panels/QualityPanel'
import { TranslationPanel } from './panels/TranslationPanel'

const PANELS: Record<SettingsSection, ComponentType> = {
  appearance: AppearancePanel,
  engines: EnginesPanel,
  translation: TranslationPanel,
  models: ModelsPanel,
  quality: QualityPanel,
  ereaders: EreadersPanel,
  advanced: AdvancedPanel,
  about: AboutPanel,
}

export function SettingsPanel({ section }: { section: SettingsSection }) {
  const Panel = PANELS[section]
  return <Panel />
}
