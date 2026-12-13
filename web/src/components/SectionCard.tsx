import { ChevronRight } from 'lucide-react'
import { Card } from '@/components/ui/card'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'

// A run page section: a card whose header folds it. Open by default.
export function SectionCard({
  title,
  meta,
  children,
}: {
  title: string
  meta?: React.ReactNode
  children: React.ReactNode
}) {
  return (
    <Card className="gap-0 rounded-lg py-0 text-[13px] ring-border">
      <Collapsible defaultOpen>
        <CollapsibleTrigger className="group flex h-11 w-full items-center gap-2 px-4 text-left outline-none hover:bg-accent/40 focus-visible:bg-accent/40">
          <ChevronRight
            className="size-3.5 text-muted-foreground transition-transform group-data-[panel-open]:rotate-90"
            aria-hidden
          />
          <span className="text-[13px] font-semibold text-foreground">{title}</span>
          {meta != null && <span className="text-xs text-muted-foreground tabular-nums">{meta}</span>}
        </CollapsibleTrigger>
        <CollapsibleContent className="border-t border-border">{children}</CollapsibleContent>
      </Collapsible>
    </Card>
  )
}
