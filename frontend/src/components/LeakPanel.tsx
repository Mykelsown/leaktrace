import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, type LeakResult } from '../api'
import { no, short } from '../context'
import { Icon, Print } from './Icon'
import { Note, Sheet } from './Sheet'
import { TxLink } from './TxStatus'

export function LeakPanel() {
  const qc = useQueryClient()
  const leaks = useQuery({ queryKey: ['leaks'], queryFn: api.leaks, refetchInterval: 10000 })
  const [busy, setBusy] = useState(false)
  const [fileName, setFileName] = useState('')
  const [result, setResult] = useState<LeakResult | null>(null)
  const [error, setError] = useState('')

  async function check(file: File | undefined) {
    if (!file) return
    setBusy(true)
    setFileName(file.name)
    setError('')
    setResult(null)
    try {
      setResult(await api.detect(file))
      qc.invalidateQueries()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="grid">
      <Sheet
        exhibit="C-01"
        title="Examine a file"
        icon="magnifier"
        note="Every licensed copy carries rows unique to the wallet that downloaded it. Put a suspect file on the bench."
      >
        <label className={`bench ${busy ? 'busy' : ''}`}>
          <input
            type="file"
            accept=".csv,text/csv,text/plain"
            onChange={(e) => {
              check(e.target.files?.[0])
              e.target.value = ''
            }}
          />
          <span className="scan-bar" />
          <Print seed={fileName || 'bench'} size={96} />
          <span className="bench-copy">
            <b>{busy ? 'Examining…' : 'Place file on bench'}</b>
            <span className="typed small-text">
              {busy ? fileName : 'CSV · header and row order do not matter'}
            </span>
          </span>
        </label>

        {error && <Note kind="error">{error}</Note>}
        {result && !result.found && (
          <Note kind="ok">No LeakTrace print in {fileName}. This copy did not come from a licensed download.</Note>
        )}
        {result?.found && (
          <div className="report">
            <h3>
              Case report <span className="big-stamp">Traced</span>
            </h3>
            <dl>
              <dt>File</dt>
              <dd>{fileName}</dd>
              <dt>License</dt>
              <dd className="mono">{no(result.license_id ?? 0)}</dd>
              <dt>Downloaded by</dt>
              <dd className="mono">{result.accessor}</dd>
              <dt>Evidence</dt>
              <dd>
                {result.matched_tokens} fingerprint row{result.matched_tokens === 1 ? '' : 's'} matched
              </dd>
              <dt>{result.already_reported ? 'On record' : 'Filed onchain'}</dt>
              <dd>{result.tx_hash && <TxLink hash={result.tx_hash} />}</dd>
            </dl>
          </div>
        )}
      </Sheet>

      <Sheet exhibit="C-02" title="Leak reports" icon="stamp" note="Permanent and public, tied to the license NFT.">
        {(leaks.data ?? []).length === 0 ? (
          <div className="blank">No leaks on record.</div>
        ) : (
          <ul className="ledger">
            {(leaks.data ?? []).map((l) => (
              <li className="entry flagged" key={l.tx_hash}>
                <Icon name="alert" size={18} className="leak-icon" />
                <div className="entry-main">
                  <div className="entry-title">
                    License {no(l.license_id)}
                    <span className="mono muted">{short(l.accessor)}</span>
                  </div>
                  <div className="entry-sub">
                    {new Date(l.created_at).toLocaleString()} · <TxLink hash={l.tx_hash} />
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Sheet>
    </div>
  )
}
