import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { type Abi, formatUnits, isAddress, parseUnits } from 'viem'
import { useConnection, useWriteContract } from 'wagmi'
import abi from '../abi/LeakTrace.json'
import { api, type Reconcile } from '../api'
import { no, short, USDC_DECIMALS, useAppConfig } from '../context'
import { useTx } from '../useTx'
import { Icon } from './Icon'
import { Note, Sheet, Stamp } from './Sheet'
import { TxStatus } from './TxStatus'

const LT = abi as Abi

export function OwnerPanel() {
  const cfg = useAppConfig()
  const { address } = useConnection()
  const qc = useQueryClient()
  const write = useWriteContract()
  const tx = useTx()

  const datasets = useQuery({ queryKey: ['datasets'], queryFn: api.datasets, refetchInterval: 10000 })
  const licenses = useQuery({
    queryKey: ['licenses', 'owner', address],
    queryFn: () => api.licenses({ dataset_owner: address! }),
    enabled: !!address,
    refetchInterval: 10000,
  })
  const mine = (datasets.data ?? []).filter((d) => d.owner.toLowerCase() === address?.toLowerCase())

  const [file, setFile] = useState<File | null>(null)
  const [price, setPrice] = useState('5')
  const [days, setDays] = useState('30')
  const [formError, setFormError] = useState('')
  const [issue, setIssue] = useState({ datasetId: '', licensee: '', days: '30', purpose: 'B2B analytics' })
  const [transfer, setTransfer] = useState<{ id: number; to: string } | null>(null)
  const [recon, setRecon] = useState<Reconcile | null>(null)
  const [reconBusy, setReconBusy] = useState(false)

  const busy = tx.state.phase === 'wallet' || tx.state.phase === 'pending'
  const refresh = () => qc.invalidateQueries()

  async function register() {
    setFormError('')
    if (!file) return setFormError('Choose a CSV file first.')
    const d = Number(days)
    if (!(d > 0)) return setFormError('License length must be more than 0 days.')
    if (!(Number(price) >= 0)) return setFormError('Price must be a number.')
    let uploaded
    try {
      uploaded = await api.upload(file)
    } catch (e) {
      return setFormError((e as Error).message)
    }
    const ok = await tx.run(`Register ${uploaded.name}`, () =>
      write.mutateAsync({
        address: cfg.leaktrace_address,
        abi: LT,
        functionName: 'registerDataset',
        args: [
          uploaded.content_hash,
          `file:${uploaded.name}`,
          parseUnits(price || '0', USDC_DECIMALS),
          BigInt(d * 86400),
        ],
      }),
    )
    if (ok) refresh()
  }

  async function issueLicense() {
    setFormError('')
    if (!issue.datasetId) return setFormError('Pick a dataset.')
    if (!isAddress(issue.licensee)) return setFormError('Partner wallet must be a valid 0x address.')
    if (!(Number(issue.days) > 0)) return setFormError('Days must be more than 0.')
    const ok = await tx.run(`Issue license to ${short(issue.licensee)}`, () =>
      write.mutateAsync({
        address: cfg.leaktrace_address,
        abi: LT,
        functionName: 'issueLicense',
        args: [BigInt(issue.datasetId), issue.licensee, BigInt(Number(issue.days) * 86400), issue.purpose],
      }),
    )
    if (ok) refresh()
  }

  async function revoke(id: number) {
    const ok = await tx.run(`Revoke license #${id}`, () =>
      write.mutateAsync({ address: cfg.leaktrace_address, abi: LT, functionName: 'revokeLicense', args: [BigInt(id)] }),
    )
    if (ok) refresh()
  }

  async function approveTransfer() {
    if (!transfer) return
    if (!isAddress(transfer.to)) return setFormError('Transfer recipient must be a valid 0x address.')
    setFormError('')
    const { id, to } = transfer
    const ok = await tx.run(`Allow license #${id} to move to ${short(to)}`, () =>
      write.mutateAsync({
        address: cfg.leaktrace_address,
        abi: LT,
        functionName: 'approveLicenseTransfer',
        args: [BigInt(id), to],
      }),
    )
    if (ok) setTransfer(null)
  }

  async function runReconcile() {
    setFormError('')
    setReconBusy(true)
    try {
      setRecon(await api.reconcile())
    } catch (e) {
      setFormError((e as Error).message)
    } finally {
      setReconBusy(false)
    }
  }

  return (
    <div className="grid">
      <Sheet
        exhibit="A-01"
        title="File a dataset"
        icon="file"
        note="The file stays on your server. Only its keccak256 hash is written onchain."
      >
        <label className="attach">
          <input type="file" accept=".csv,text/csv" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          <Icon name="clip" size={22} />
          <span>{file ? <b>{file.name}</b> : 'Attach a CSV'}</span>
          <span className="typed">{file ? `${(file.size / 1024).toFixed(1)} KB` : 'exhibit'}</span>
        </label>
        <div className="row">
          <label className="unit">
            License price
            <input value={price} onChange={(e) => setPrice(e.target.value)} inputMode="decimal" />
            <span>USDC</span>
          </label>
          <label className="unit">
            License length
            <input value={days} onChange={(e) => setDays(e.target.value)} inputMode="numeric" />
            <span>days</span>
          </label>
        </div>
        <button className="block" onClick={register} disabled={!address || busy}>
          <Icon name="upload" size={18} /> Upload and file onchain
        </button>

        <div className="sheet-sub">A-02 · Issue a B2B license</div>
        <div className="row">
          <label>
            Dataset
            <select value={issue.datasetId} onChange={(e) => setIssue({ ...issue, datasetId: e.target.value })}>
              <option value="">Select</option>
              {mine.map((d) => (
                <option key={d.dataset_id} value={d.dataset_id}>
                  #{d.dataset_id} {d.name ?? short(d.content_hash)}
                </option>
              ))}
            </select>
          </label>
          <label className="unit">
            Length
            <input value={issue.days} onChange={(e) => setIssue({ ...issue, days: e.target.value })} />
            <span>days</span>
          </label>
        </div>
        <label>
          Partner wallet
          <input
            className="mono"
            placeholder="0x…"
            value={issue.licensee}
            onChange={(e) => setIssue({ ...issue, licensee: e.target.value.trim() })}
          />
        </label>
        <label>
          Purpose, stored onchain
          <input value={issue.purpose} onChange={(e) => setIssue({ ...issue, purpose: e.target.value })} />
        </label>
        <button className="block brown" onClick={issueLicense} disabled={!address || busy}>
          <Icon name="key" size={18} /> Issue license NFT
        </button>
        {formError && <Note kind="error">{formError}</Note>}
        <TxStatus state={tx.state} />
      </Sheet>

      <Sheet exhibit="A-03" title="Case register" icon="cabinet" note="Datasets filed by this wallet and who holds them.">
        {mine.length === 0 ? (
          <div className="blank">No datasets filed yet.</div>
        ) : (
          <ul className="ledger">
            {mine.map((d) => (
              <li className="entry" key={d.dataset_id}>
                <span className="entry-no">{no(d.dataset_id)}</span>
                <div className="entry-main">
                  <div className="entry-title">{d.name ?? <Stamp tone="bad">file missing</Stamp>}</div>
                  <div className="entry-sub">
                    {d.licenses} license{d.licenses === 1 ? '' : 's'} · {Math.round(d.license_duration / 86400)} day term
                  </div>
                </div>
                <span className="amount">
                  <Icon name="coin" size={15} />
                  {formatUnits(BigInt(d.price), USDC_DECIMALS)}
                </span>
              </li>
            ))}
          </ul>
        )}

        <div className="sheet-sub">Licenses on my data</div>
        {(licenses.data ?? []).length === 0 ? (
          <div className="blank">No licenses issued yet.</div>
        ) : (
          <ul className="ledger">
            {(licenses.data ?? []).map((l) => (
              <li key={l.license_id} style={{ listStyle: 'none' }}>
                <div className={`entry ${l.leaks ? 'flagged' : ''}`}>
                  <span className="entry-no">{no(l.license_id)}</span>
                  <div className="entry-main">
                    <div className="entry-title">
                      <span className="mono">{short(l.holder)}</span>
                      {l.revoked ? (
                        <Stamp tone="bad">Revoked</Stamp>
                      ) : l.expired ? (
                        <Stamp>Expired</Stamp>
                      ) : (
                        <Stamp tone="ok">Active</Stamp>
                      )}
                      {l.leaks > 0 && <Stamp tone="bad">Leaked</Stamp>}
                    </div>
                    <div className="entry-sub">
                      {l.purpose || 'No purpose given'} · {l.downloads} download{l.downloads === 1 ? '' : 's'}
                    </div>
                  </div>
                  {!l.revoked && (
                    <div className="entry-actions">
                      <button
                        className="plain small icon-only"
                        title="Allow this license to be transferred"
                        aria-label="Allow transfer"
                        onClick={() => setTransfer(transfer?.id === l.license_id ? null : { id: l.license_id, to: '' })}
                      >
                        <Icon name="transfer" size={16} />
                      </button>
                      <button
                        className="danger small icon-only"
                        title="Revoke license"
                        aria-label="Revoke license"
                        disabled={busy}
                        onClick={() => revoke(l.license_id)}
                      >
                        <Icon name="revoke" size={16} />
                      </button>
                    </div>
                  )}
                </div>
                {transfer?.id === l.license_id && (
                  <div className="inline-form">
                    <label style={{ flex: 1, margin: 0 }}>
                      Allow transfer to
                      <input
                        className="mono"
                        autoFocus
                        placeholder="0x…"
                        value={transfer.to}
                        onChange={(e) => setTransfer({ ...transfer, to: e.target.value.trim() })}
                      />
                    </label>
                    <button className="small" disabled={busy} onClick={approveTransfer}>
                      Allow
                    </button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}

        <div className="sheet-sub">A-04 · Chain vs database</div>
        <button className="plain" onClick={runReconcile} disabled={reconBusy}>
          <Icon name="sync" size={18} /> {reconBusy ? 'Checking…' : 'Run reconcile'}
        </button>
        {recon &&
          (recon.in_sync ? (
            <Note kind="ok">
              In sync. {recon.chain_licenses} license{recon.chain_licenses === 1 ? '' : 's'} onchain,{' '}
              {recon.db_licenses} indexed.
            </Note>
          ) : (
            <Note kind="error">
              {recon.issues.map((i) => (
                <div key={i.license_id + i.field}>
                  #{i.license_id} {i.field}: db {String(i.db)}, chain {String(i.chain)}
                </div>
              ))}
            </Note>
          ))}
      </Sheet>
    </div>
  )
}
