import { useState, type FormEvent } from 'react'
import { friendlyMessage } from '../../api/errors'
import type { Incident, IncidentType } from '../../api/types'
import { useAudit, useIncidents, useReportIncident, useUpdateIncident } from '../../api/workspace'
import { Alert } from '../../components/ui/Alert'
import { Button } from '../../components/ui/Button'
import { Card, CardTitle } from '../../components/ui/Card'
import { Skeleton } from '../../components/ui/Feedback'
import { SelectField, TextAreaField } from '../../components/ui/Field'
import { Modal } from '../../components/ui/Modal'
import { useToast } from '../../components/ui/toast'
import { auditSummary } from '../../features/workspace/audit'
import { incidentsRelevant } from '../../features/workspace/tabs'
import { formatDateTime, zoneAbbreviation } from '../../lib/format'
import { cn } from '../../lib/cn'
import { Pill } from './Pill'
import { INCIDENT_TONES } from './pillTones'
import type { TabProps } from './types'

const INCIDENT_TYPES: { value: IncidentType; label: string }[] = [
  { value: 'CANT_PARTICIPATE', label: 'Unable to participate due to emergency' },
  { value: 'GIFT_PROBLEM', label: 'Gift / delivery problem' },
  { value: 'OTHER', label: 'Other post-finalization issue' },
]

const typeLabel = (t: IncidentType) => INCIDENT_TYPES.find((x) => x.value === t)?.label ?? t

/** Incidents & Audit (§3.8, §3.2). */
export function IncidentsTab({ view, timeZone }: TabProps) {
  const organizer = view.viewer.isOrganizer
  const incidents = incidentsRelevant(view)
  const canReport = view.status === 'FINALIZED' && view.viewer.participationStatus === 'active'
  return (
    <div className="grid grid-cols-1 items-start gap-gutter-lg lg:grid-cols-12">
      {incidents ? (
        <div className={cn('flex flex-col gap-gutter-md', organizer ? 'lg:col-span-5' : 'lg:col-span-12 lg:max-w-3xl')}>
          {canReport ? <ReportForm exchangeId={view.id} /> : null}
          <IncidentList
            exchangeId={view.id}
            organizer={organizer}
            canManage={organizer && view.status === 'FINALIZED'}
            timeZone={timeZone}
          />
        </div>
      ) : null}
      {organizer ? (
        <div className={incidents ? 'lg:col-span-7' : 'lg:col-span-12'}>
          <AuditTrail exchangeId={view.id} timeZone={timeZone} />
        </div>
      ) : null}
    </div>
  )
}

// ---------------------------------------------------------------- report
function ReportForm({ exchangeId }: { exchangeId: string }) {
  const [type, setType] = useState<IncidentType>('CANT_PARTICIPATE')
  const [description, setDescription] = useState('')
  const [error, setError] = useState<string | null>(null)
  const report = useReportIncident(exchangeId)
  const toast = useToast()

  function submit(event: FormEvent) {
    event.preventDefault()
    const text = description.trim()
    if (!text) return setError('Describe the situation for the organizer.')
    if (text.length > 1000) return setError('Use at most 1000 characters.')
    setError(null)
    report.mutate(
      { type, description: text },
      {
        onSuccess: () => {
          setDescription('')
          toast.show('Report sent. The organizer has been notified.', 'success')
        },
      },
    )
  }

  return (
    <Card>
      <CardTitle>Emergency Incident Report</CardTitle>
      <p className="font-body text-body-md text-light-on-surface-variant">
        Available after finalization. Assignments are never silently reassigned once purchasing has begun: the organizer
        decides what happens.
      </p>
      <form noValidate onSubmit={submit} className="flex flex-col gap-gutter-sm">
        <SelectField label="Incident type" value={type} onChange={(e) => setType(e.target.value as IncidentType)}>
          {INCIDENT_TYPES.map((t) => (
            <option key={t.value} value={t.value}>
              {t.label}
            </option>
          ))}
        </SelectField>
        <TextAreaField
          label="Description"
          rows={3}
          placeholder="Explain the situation for the organizer..."
          value={description}
          onChange={(e) => {
            setDescription(e.target.value)
            setError(null)
          }}
          error={error}
        />
        {report.isError ? <Alert variant="error">{friendlyMessage(report.error)}</Alert> : null}
        <Button type="submit" variant="secondary" loading={report.isPending}>
          Submit Incident Report
        </Button>
      </form>
    </Card>
  )
}

// ---------------------------------------------------------------- list
function IncidentList({
  exchangeId,
  organizer,
  canManage,
  timeZone,
}: {
  exchangeId: string
  organizer: boolean
  canManage: boolean
  timeZone: string
}) {
  const incidents = useIncidents(exchangeId, true)
  const [updating, setUpdating] = useState<{ incident: Incident; status: 'acknowledged' | 'resolved' } | null>(null)

  if (incidents.isPending) return <Skeleton className="h-32 rounded-md bg-light-surface-container-lowest/70" />
  if (incidents.isError) return <Alert variant="error">{friendlyMessage(incidents.error)}</Alert>

  const list = incidents.data
  const open = list.filter((i) => i.status !== 'resolved').length
  if (list.length === 0) {
    return (
      <Card className="gap-1 p-gutter-md">
        <div className="flex items-center justify-between">
          <span className="font-title text-title-md text-light-on-surface">No open incidents</span>
          <Pill tone="success">Clear</Pill>
        </div>
        <p className="font-body text-body-md text-light-on-surface-variant">
          {organizer ? 'Submitted incidents appear here for your review.' : 'Submitted incidents appear here for organizer review.'}
        </p>
      </Card>
    )
  }

  return (
    <section className="flex flex-col gap-gutter-sm" aria-labelledby="incident-list-title">
      <h2 id="incident-list-title" className="font-headline text-headline-md text-light-on-primary">
        {organizer ? 'Reported incidents' : 'My reports'} ({open} open)
      </h2>
      <ul className="flex flex-col gap-gutter-sm">
        {list.map((i) => (
          <li
            key={i.incidentId}
            className="flex flex-col gap-gutter-xs rounded-md border border-light-outline-variant bg-light-surface-container-lowest p-gutter-md"
          >
            <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
              <span className="font-title text-title-md text-light-on-surface">{typeLabel(i.type)}</span>
              <Pill tone={INCIDENT_TONES[i.status] ?? 'neutral'}>{i.status}</Pill>
            </div>
            <p className="font-body text-label-sm text-light-on-surface-variant">
              {i.reporter ? `${i.reporter.displayName ?? 'A participant'} · ` : ''}
              {formatDateTime(i.createdAt, timeZone)}
            </p>
            <p className="whitespace-pre-line break-words font-body text-body-md text-light-on-surface">{i.description}</p>
            {i.organizerNote ? (
              <div className="rounded border border-light-outline-variant bg-light-surface-container-low p-gutter-sm">
                <span className="block font-label text-label-sm text-light-on-surface-variant">ORGANIZER NOTE</span>
                <p className="whitespace-pre-line break-words font-body text-body-md text-light-on-surface">
                  {i.organizerNote}
                </p>
              </div>
            ) : null}
            {canManage && i.status !== 'resolved' ? (
              <div className="flex flex-wrap gap-gutter-sm pt-gutter-xs">
                {i.status === 'open' ? (
                  <Button size="sm" variant="outline" onClick={() => setUpdating({ incident: i, status: 'acknowledged' })}>
                    Acknowledge
                  </Button>
                ) : null}
                <Button size="sm" variant="secondary" onClick={() => setUpdating({ incident: i, status: 'resolved' })}>
                  Resolve
                </Button>
              </div>
            ) : null}
          </li>
        ))}
      </ul>
      {updating ? (
        <UpdateIncidentDialog
          exchangeId={exchangeId}
          incident={updating.incident}
          status={updating.status}
          onClose={() => setUpdating(null)}
        />
      ) : null}
    </section>
  )
}

function UpdateIncidentDialog({
  exchangeId,
  incident,
  status,
  onClose,
}: {
  exchangeId: string
  incident: Incident
  status: 'acknowledged' | 'resolved'
  onClose: () => void
}) {
  const [note, setNote] = useState(incident.organizerNote ?? '')
  const update = useUpdateIncident(exchangeId)
  const toast = useToast()
  const tooLong = note.length > 1000

  return (
    <Modal
      open
      title={status === 'resolved' ? 'Resolve incident' : 'Acknowledge incident'}
      onClose={onClose}
      dismissible={!update.isPending}
      footer={
        <>
          <Button variant="outline" onClick={onClose} disabled={update.isPending}>
            Cancel
          </Button>
          <Button
            loading={update.isPending}
            disabled={tooLong}
            onClick={() =>
              update.mutate(
                { incidentId: incident.incidentId, status, organizerNote: note.trim() || undefined },
                {
                  onSuccess: () => {
                    toast.show(status === 'resolved' ? 'Incident resolved.' : 'Incident acknowledged.', 'success')
                    onClose()
                  },
                },
              )
            }
          >
            {status === 'resolved' ? 'Mark resolved' : 'Acknowledge'}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-gutter-md">
        <p className="font-body text-body-md text-light-on-surface">{typeLabel(incident.type)}</p>
        <TextAreaField
          label="Note to the reporter (optional)"
          rows={3}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          error={tooLong ? 'Use at most 1000 characters.' : null}
        />
        {update.isError ? <Alert variant="error">{friendlyMessage(update.error)}</Alert> : null}
      </div>
    </Modal>
  )
}

// ---------------------------------------------------------------- audit (organizer)
function AuditTrail({ exchangeId, timeZone }: { exchangeId: string; timeZone: string }) {
  const audit = useAudit(exchangeId, true)
  const entries = audit.data?.pages.flatMap((p) => p.items) ?? []
  const abbr = zoneAbbreviation(new Date(), timeZone)

  return (
    <section className="overflow-hidden rounded-md border border-light-outline-variant bg-light-surface-container-lowest">
      <div className="flex flex-wrap items-center justify-between gap-gutter-sm border-b border-light-outline-variant p-gutter-lg">
        <div>
          <h2 className="font-headline text-headline-md text-light-on-surface">Non-Sensitive Audit Trail</h2>
          <p className="font-body text-body-md text-light-on-surface-variant">
            Organizer-only log of lifecycle events. Never records giver-to-recipient mappings.
          </p>
        </div>
        <Pill>Organizer Only</Pill>
      </div>
      {audit.isPending ? (
        <div className="p-gutter-lg">
          <Skeleton className="h-40" />
        </div>
      ) : audit.isError ? (
        <div className="p-gutter-lg">
          <Alert variant="error">{friendlyMessage(audit.error)}</Alert>
        </div>
      ) : entries.length === 0 ? (
        <p className="p-gutter-lg font-body text-body-md text-light-on-surface-variant">No events yet.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <thead className="border-b border-light-outline-variant bg-light-surface-container-low">
              <tr>
                <th scope="col" className="px-gutter-md py-gutter-sm font-label text-label-sm text-light-on-surface-variant">
                  TIMESTAMP ({abbr})
                </th>
                <th scope="col" className="px-gutter-md py-gutter-sm font-label text-label-sm text-light-on-surface-variant">
                  EVENT
                </th>
                <th scope="col" className="px-gutter-md py-gutter-sm font-label text-label-sm text-light-on-surface-variant">
                  SUMMARY
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-light-outline-variant font-body text-body-md">
              {entries.map((e) => (
                <tr key={e.id}>
                  <td className="whitespace-nowrap px-gutter-md py-gutter-sm font-mono text-label-sm tabular-nums text-light-on-surface-variant">
                    {formatDateTime(e.createdAt, timeZone, { zone: false })}
                  </td>
                  <td className="px-gutter-md py-gutter-sm font-mono text-label-sm">{e.eventType}</td>
                  <td className="px-gutter-md py-gutter-sm">{auditSummary(e)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {audit.hasNextPage ? (
        <div className="flex justify-center border-t border-light-outline-variant p-gutter-md">
          <Button variant="outline" size="sm" loading={audit.isFetchingNextPage} onClick={() => void audit.fetchNextPage()}>
            Load more
          </Button>
        </div>
      ) : null}
    </section>
  )
}
