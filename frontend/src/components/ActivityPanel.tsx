import { useQuery } from '@tanstack/react-query'
import { api, type ChainEvent } from '../api'
import { short } from '../context'
import { Icon } from './Icon'
import { TxLink } from './TxStatus'

type Look = { text: string; tone: '' | 'purple' | 'brown' | 'red' }

function describe(e: ChainEvent): Look {
  const a = e.args as Record<string, string>
  switch (e.name) {
    case 'DatasetRegistered':
      return { text: `Dataset #${a.datasetId} filed by ${short(a.owner)}`, tone: 'purple' }
    case 'LicenseIssued':
      return { text: `License #${a.licenseId} issued to ${short(a.licensee)}`, tone: 'brown' }
    case 'Transfer':
      return { text: `License #${a.tokenId} moved to ${short(a.to)}`, tone: '' }
    case 'LicenseRevoked':
      return { text: `License #${a.licenseId} revoked`, tone: 'red' }
    case 'TransferApproved':
      return { text: `Transfer of #${a.licenseId} allowed to ${short(a.to)}`, tone: 'brown' }
    case 'AccessLogged':
      return { text: `${short(a.accessor)} downloaded under #${a.licenseId}`, tone: '' }
    case 'LeakReported':
      return { text: `Leak traced to ${short(a.accessor)}, license #${a.licenseId}`, tone: 'red' }
    case 'DatasetActiveSet':
      return { text: `Dataset #${a.datasetId} ${a.active ? 'listed' : 'withdrawn'}`, tone: '' }
    default:
      return { text: e.name, tone: '' }
  }
}

export function ActivityPanel() {
  const q = useQuery({ queryKey: ['activity'], queryFn: api.activity, refetchInterval: 10000 })
  const events = (q.data ?? []).filter((e) => !(e.name === 'Transfer' && /^0x0+$/.test(String(e.args.from))))
  return (
    <aside className="log">
      <header className="sheet-head">
        <Icon name="seismo" size={22} />
        <h2>Evidence log</h2>
        <span className="exhibit">{String(events.length).padStart(2, '0')}</span>
      </header>
      {q.error && <div className="note error">{(q.error as Error).message}</div>}
      {events.length === 0 && !q.isLoading ? (
        <div className="blank">No entries yet. Contract events land here as they are indexed.</div>
      ) : (
        <ul className="log-list">
          {events.map((e) => {
            const look = describe(e)
            return (
              <li key={e.tx_hash + e.name + JSON.stringify(e.args)} className={e.name === 'LeakReported' ? 'leak' : ''}>
                <span className={`log-mark ${look.tone}`} />
                <div>
                  <div className="log-text">{look.text}</div>
                  <div className="log-meta">
                    BLK {e.block_number} · <TxLink hash={e.tx_hash} />
                  </div>
                </div>
              </li>
            )
          })}
        </ul>
      )}
    </aside>
  )
}
