import { Segmented } from '@/components/Segmented'
import { LOCALE_NAMES, LOCALES, useLocale, useT } from '@/i18n'

/** Picks the language of the interface (each language named in itself); the change is immediate. */
export function InterfaceLanguage({ id }: { id?: string }) {
  const t = useT()
  const locale = useLocale((s) => s.locale)
  return (
    <div id={id}>
      <Segmented
        aria-label={t.common.interfaceLanguage}
        value={locale}
        onValueChange={(v) => useLocale.getState().setLocale(v)}
        items={LOCALES.map((l) => ({ value: l, label: <span lang={l}>{LOCALE_NAMES[l]}</span> }))}
      />
    </div>
  )
}
