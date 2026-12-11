import { useAppConfig } from '../context'
import type { TxState } from '../useTx'
import { Icon } from './Icon'

const LINES = ['Signature requested in wallet', 'Broadcast, waiting for block', 'Confirmed onchain']
const ORDER = { idle: -1, wallet: 0, pending: 1, confirmed: 3, failed: -1 }

export function TxLink({ hash }: { hash: string }) {
  const cfg = useAppConfig()
  const label = `${hash.slice(0, 8)}…${hash.slice(-6)}`
  return cfg.explorer_url ? (
    <a href={`${cfg.explorer_url}/tx/${hash}`} target="_blank" rel="noreferrer" className="mono">
      {label} <Icon name="external" size={11} />
    </a>
  ) : (
    <span className="mono">{label}</span>
  )
}

/** Transaction progress, printed like a typed receipt. */
export function TxStatus({ state }: { state: TxState }) {
  if (state.phase === 'idle') return null
  const failedAt = state.phase === 'failed' ? (state.hash ? 1 : 0) : -1
  const current = ORDER[state.phase]
  return (
    <div className="receipt" aria-live="polite">
      <div className="receipt-title">{state.label ?? 'Transaction'}</div>
      {LINES.map((text, i) => {
        let cls = ''
        let box = '[ ]'
        if (failedAt === i) {
          cls = 'fail'
          box = '[!]'
        } else if (failedAt >= 0 ? i < failedAt : i < current) {
          cls = 'done'
          box = '[x]'
        } else if (i === current) {
          cls = 'active'
          box = '[>]'
        }
        return (
          <div key={text} className={`receipt-line ${cls}`}>
            <span>{box}</span>
            <span>
              {text} {cls === 'active' && <span className="cursor" />}
            </span>
          </div>
        )
      })}
      {(state.hash || state.error) && (
        <div className="receipt-foot">
          {state.hash && (
            <div>
              TX <TxLink hash={state.hash} />
            </div>
          )}
          {state.error && <div className="err">{state.error}</div>}
        </div>
      )}
    </div>
  )
}
