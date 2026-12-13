import { FileText, MessageSquareText } from 'lucide-react'
import { ScrollArea } from '@/components/ui/scroll-area'
import { Separator } from '@/components/ui/separator'
import type { Agent } from '@/lib/api'
import { dateTime } from '@/lib/format'
import { elapsed } from './AgentList'
import { AgentStateIcon } from './StatusBadge'

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[96px_minmax(0,1fr)] gap-3 py-1">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words text-[13px]">{children}</dd>
    </div>
  )
}

export function AgentDetail({ agent, now }: { agent: Agent | null; now: number }) {
  if (!agent) {
    return (
      <div className="flex h-full items-center justify-center p-8 text-muted-foreground">
        Select an agent to see its result.
      </div>
    )
  }
  return (
    <ScrollArea className="h-full">
      <div className="space-y-4 p-5">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <AgentStateIcon state={agent.state} withLabel />
            {agent.uncertain && <span className="text-xs text-amber-400">pairing uncertain</span>}
          </div>
          <h3 className="font-mono text-sm font-semibold break-all text-foreground">{agent.agent_type || 'agent'}</h3>
          {agent.description && <p className="text-muted-foreground">{agent.description}</p>}
        </div>
        <dl>
          <Field label="Started">{dateTime(agent.started_at)}</Field>
          <Field label="Finished">
            {agent.finished_at ? dateTime(agent.finished_at) : <span className="text-muted-foreground">not yet</span>}
          </Field>
          <Field label={agent.state === 'done' ? 'Duration' : 'Elapsed'}>
            <span className="tabular-nums">{elapsed(agent, now)}</span>
          </Field>
          {agent.parent_type && <Field label="Started by">{agent.parent_type}</Field>}
          {agent.children.started > 0 && (
            <Field label="Agents">
              <span className="tabular-nums">
                {agent.children.started} started, {agent.children.done} done
              </span>
            </Field>
          )}
        </dl>
        {agent.prompt && (
          <div className="space-y-1.5">
            <div className="text-xs font-medium text-muted-foreground">Prompt (start)</div>
            <pre className="max-h-40 overflow-auto rounded-md border border-border bg-background/60 p-3 font-mono text-xs leading-5 whitespace-pre-wrap text-muted-foreground">
              {agent.prompt}
            </pre>
          </div>
        )}
        <Separator />
        <div className="space-y-1.5">
          <div className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
            {agent.result_source === 'file' ? (
              <>
                <FileText className="size-3.5" aria-hidden />
                <span>
                  Result from <code className="font-mono text-foreground">.verk/egm/reviewers/{agent.result_file}</code>
                </span>
              </>
            ) : agent.result_source === 'answer' ? (
              <>
                <MessageSquareText className="size-3.5" aria-hidden />
                <span>Last message</span>
              </>
            ) : (
              <span>Result</span>
            )}
            {agent.excerpt && (
              <span className="rounded border border-border px-1.5 text-[11px] text-muted-foreground">excerpt</span>
            )}
          </div>
          {agent.result ? (
            <pre className="rounded-md border border-border bg-background/60 p-3 font-mono text-xs leading-5 break-words whitespace-pre-wrap text-foreground">
              {agent.result}
            </pre>
          ) : (
            <p className="text-muted-foreground">
              {agent.state === 'running' ? 'Still running.' : 'No result recorded.'}
            </p>
          )}
        </div>
      </div>
    </ScrollArea>
  )
}
