/** Text whose `backticked` parts are commands (engine setup hints): shown as code. */
export function CodeText({ text, className }: { text: string; className?: string }) {
  const parts = text.split('`')
  return (
    <span className={className}>
      {parts.map((part, i) =>
        i % 2 === 1 ? (
          <code key={i} className="rounded bg-foreground/[0.07] px-1 py-0.5 font-mono text-[0.85em] text-foreground/90">
            {part}
          </code>
        ) : (
          part
        ),
      )}
    </span>
  )
}
