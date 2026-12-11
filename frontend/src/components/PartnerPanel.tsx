import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { type Abi, formatUnits } from 'viem'
import { useConnection, usePublicClient, useReadContract, useSignMessage, useWriteContract } from 'wagmi'
import abi from '../abi/LeakTrace.json'
import { api, type Dataset } from '../api'
import { ERC20_ABI, no, USDC_DECIMALS, useAppConfig } from '../context'
import { friendlyError, useTx } from '../useTx'
import { Icon, Print } from './Icon'
import { Note, Sheet, Stamp } from './Sheet'
import { TxLink, TxStatus } from './TxStatus'

const LT = abi as Abi

export function PartnerPanel() {
  const cfg = useAppConfig()
  const { address } = useConnection()
  const client = usePublicClient()
  const qc = useQueryClient()
  const write = useWriteContract()
  const sign = useSignMessage()
  const tx = useTx()
  const [purpose, setPurpose] = useState('Model training')
  const [downloading, setDownloading] = useState<number | null>(null)
  const [msg, setMsg] = useState<{ kind: 'ok' | 'error'; text: string; tx?: string } | null>(null)

  const datasets = useQuery({ queryKey: ['datasets'], queryFn: api.datasets, refetchInterval: 10000 })
  const licenses = useQuery({
    queryKey: ['licenses', 'holder', address],
    queryFn: () => api.licenses({ holder: address! }),
    enabled: !!address,
    refetchInterval: 10000,
  })
  const balance = useReadContract({
    address: cfg.usdc_address,
    abi: ERC20_ABI,
    functionName: 'balanceOf',
    args: address ? [address] : undefined,
    query: { enabled: !!address, refetchInterval: 10000 },
  })

  const forSale = (datasets.data ?? []).filter((d) => d.active && BigInt(d.price) > 0n && d.file_uploaded)
  const busy = tx.state.phase === 'wallet' || tx.state.phase === 'pending'

  // ERC-20 flow: approve exactly the price if allowance is short, then purchase.
  async function buy(d: Dataset) {
    setMsg(null)
    const price = BigInt(d.price)
    const allowance = (await client!.readContract({
      address: cfg.usdc_address,
      abi: ERC20_ABI,
      functionName: 'allowance',
      args: [address!, cfg.leaktrace_address],
    })) as bigint
    if (allowance < price) {
      const ok = await tx.run(`Step 1 of 2 · allow ${formatUnits(price, USDC_DECIMALS)} USDC`, () =>
        write.mutateAsync({
          address: cfg.usdc_address,
          abi: ERC20_ABI,
          functionName: 'approve',
          args: [cfg.leaktrace_address, price],
        }),
      )
      if (!ok) return
    }
    const ok = await tx.run(`Step 2 of 2 · buy license for dataset #${d.dataset_id}`, () =>
      write.mutateAsync({
        address: cfg.leaktrace_address,
        abi: LT,
        functionName: 'purchaseLicense',
        args: [BigInt(d.dataset_id), purpose],
      }),
    )
    if (ok) qc.invalidateQueries()
  }

  async function download(licenseId: number) {
    setMsg(null)
    setDownloading(licenseId)
    try {
      const { message, timestamp } = await api.downloadMessage(licenseId, address!)
      const signature = await sign.mutateAsync({ message })
      const res = await api.download(licenseId, address!, timestamp, signature)
      const url = URL.createObjectURL(res.blob)
      const a = document.createElement('a')
      a.href = url
      a.download = res.name
      a.click()
      URL.revokeObjectURL(url)
      setMsg({ kind: 'ok', text: `${res.name} downloaded. Access recorded onchain`, tx: res.accessTx ?? undefined })
      qc.invalidateQueries()
    } catch (e) {
      setMsg({ kind: 'error', text: friendlyError(e) })
    } finally {
      setDownloading(null)
    }
  }

  const licenseList = licenses.data ?? []

  return (
    <div className="grid">
      <Sheet
        exhibit="B-01"
        title="Datasets on offer"
        icon="cabinet"
        note="Pay in testnet USDC. The license lands in your wallet as an NFT."
        right={
          <span className="amount" title="Your USDC balance">
            <Icon name="coin" size={15} />
            {balance.data !== undefined ? formatUnits(balance.data as bigint, USDC_DECIMALS) : '…'}
          </span>
        }
      >
        <label>
          Purpose, stored onchain
          <input value={purpose} onChange={(e) => setPurpose(e.target.value)} />
        </label>
        {forSale.length === 0 ? (
          <div className="blank">No datasets on offer yet.</div>
        ) : (
          <ul className="ledger">
            {forSale.map((d) => (
              <li className="entry" key={d.dataset_id}>
                <span className="entry-no">{no(d.dataset_id)}</span>
                <div className="entry-main">
                  <div className="entry-title">{d.name}</div>
                  <div className="entry-sub">{Math.round(d.license_duration / 86400)} day term</div>
                </div>
                <span className="amount">
                  <Icon name="coin" size={15} />
                  {formatUnits(BigInt(d.price), USDC_DECIMALS)}
                </span>
                <button className="small" disabled={!address || busy} onClick={() => buy(d)}>
                  Buy
                </button>
              </li>
            ))}
          </ul>
        )}
        <TxStatus state={tx.state} />
      </Sheet>

      <Sheet
        exhibit="B-02"
        title="My licenses"
        icon="key"
        note="Downloads are signed by your wallet. Your copy carries this print."
      >
        {address && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 14, marginBottom: 14 }}>
            <Print seed={address.toLowerCase()} size={64} className="mine" />
            <div className="typed small-text muted">
              WALLET PRINT
              <br />
              <span style={{ color: 'var(--tan)' }}>{address.slice(0, 10)}…</span>
            </div>
          </div>
        )}
        {licenseList.length === 0 ? (
          <div className="blank">You hold no licenses.</div>
        ) : (
          <ul className="ledger">
            {licenseList.map((l) => {
              const usable = !l.revoked && !l.expired
              return (
                <li className="entry" key={l.license_id}>
                  <span className="entry-no">{no(l.license_id)}</span>
                  <div className="entry-main">
                    <div className="entry-title">{l.dataset_name ?? `dataset #${l.dataset_id}`}</div>
                    <div className="entry-sub">
                      {usable ? (
                        <Stamp tone="ok">Valid to {new Date(l.expires_at * 1000).toLocaleDateString()}</Stamp>
                      ) : (
                        <Stamp tone="bad">{l.revoked ? 'Revoked' : 'Expired'}</Stamp>
                      )}
                    </div>
                  </div>
                  <button
                    className="small brown"
                    disabled={!usable || downloading !== null}
                    onClick={() => download(l.license_id)}
                  >
                    <Icon name="download" size={16} />
                    {downloading === l.license_id ? 'Sign…' : 'Download'}
                  </button>
                </li>
              )
            })}
          </ul>
        )}
        {msg && (
          <Note kind={msg.kind === 'ok' ? 'ok' : 'error'}>
            {msg.text} {msg.tx && <TxLink hash={msg.tx} />}
          </Note>
        )}
      </Sheet>
    </div>
  )
}
