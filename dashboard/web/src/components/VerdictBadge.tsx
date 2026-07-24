import * as Tooltip from '@radix-ui/react-tooltip'

export default function VerdictBadge({ verdict, reason }: { verdict: string; reason?: string }) {
  const badge = <span className={`badge ${verdict}`}>{verdict}</span>
  if (!reason) return badge
  return (
    <Tooltip.Provider delayDuration={200}>
      <Tooltip.Root>
        <Tooltip.Trigger asChild>{badge}</Tooltip.Trigger>
        <Tooltip.Portal>
          <Tooltip.Content className="select-content" style={{ maxWidth: 280, padding: '8px 12px', fontSize: 12.5 }} sideOffset={6}>
            {reason}
          </Tooltip.Content>
        </Tooltip.Portal>
      </Tooltip.Root>
    </Tooltip.Provider>
  )
}
