import { Check, ChevronsUpDown } from 'lucide-react'
import { useState } from 'react'
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from '@/components/ui/command'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { useT } from '@/i18n'
import { languageName, languageOptions } from '@/lib/languages'
import { cn } from '@/lib/utils'

/**
 * A searchable language picker, with the languages named in the interface language. `allowAuto`
 * adds "Detect automatically" for source languages.
 */
export function LanguageSelect({
  value,
  onChange,
  allowAuto,
  id,
  className,
}: {
  value: string
  onChange: (tag: string) => void
  allowAuto?: boolean
  id?: string
  className?: string
}) {
  const [open, setOpen] = useState(false)
  const t = useT().shell.languageSelect
  const label = value === 'auto' ? t.detect : languageName(value)
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          id={id}
          type="button"
          role="combobox"
          aria-expanded={open}
          className={cn(
            'flex h-8 min-w-48 items-center justify-between gap-2 rounded-lg border border-input bg-transparent px-2.5 text-sm outline-none transition-colors hover:bg-foreground/[0.03] focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 dark:bg-input/30',
            className,
          )}
        >
          <span className="truncate">{label}</span>
          <ChevronsUpDown className="size-3.5 text-muted-foreground" />
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-64 p-0" align="start">
        <Command>
          <CommandInput placeholder={t.search} />
          <CommandList>
            <CommandEmpty>{t.empty}</CommandEmpty>
            <CommandGroup>
              {allowAuto && (
                <CommandItem value={`auto ${t.detect}`} onSelect={() => (onChange('auto'), setOpen(false))}>
                  {t.detect}
                  {value === 'auto' && <Check className="ml-auto" />}
                </CommandItem>
              )}
              {languageOptions().map((o) => (
                <CommandItem key={o.tag} value={`${o.tag} ${o.name}`} onSelect={() => (onChange(o.tag), setOpen(false))}>
                  <span className="truncate">{o.name}</span>
                  <span className="ml-auto text-xs text-faint">{o.tag}</span>
                  {value === o.tag && <Check />}
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  )
}
