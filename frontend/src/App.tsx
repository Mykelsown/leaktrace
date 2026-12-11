import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useChainId, useConnect, useConnection, useConnectors, useDisconnect, useSwitchChain } from 'wagmi'
import { api } from './api'
import { ActivityPanel } from './components/ActivityPanel'
import { Icon, type IconName, Mark, Print } from './components/Icon'
import { LeakPanel } from './components/LeakPanel'
import { OwnerPanel } from './components/OwnerPanel'
import { PartnerPanel } from './components/PartnerPanel'
import { Note } from './components/Sheet'
import { ConfigContext, short } from './context'
import { friendlyError } from './useTx'

type Tab = 'owner' | 'partner' | 'leak'
const TABS: { key: Tab; no: string; label: string; icon: IconName }[] = [
  { key: 'owner', no: 'A', label: 'Data owner', icon: 'cabinet' },
  { key: 'partner', no: 'B', label: 'Partner', icon: 'key' },
  { key: 'leak', no: 'C', label: 'Leak check', icon: 'magnifier' },
]

function Totals() {
  const datasets = useQuery({ queryKey: ['datasets'], queryFn: api.datasets, refetchInterval: 10000 })
  const licenses = useQuery({ queryKey: ['licenses', 'all'], queryFn: () => api.licenses({}), refetchInterval: 10000 })
  const leaks = useQuery({ queryKey: ['leaks'], queryFn: api.leaks, refetchInterval: 10000 })
  const n = (v?: unknown[]) => (v ? String(v.length).padStart(2, '0') : '--')
  return (
    <aside className="totals">
      <div className="totals-head">Case totals, live from chain</div>
      <div className="total">
        <span className="total-label">Datasets filed</span>
        <span className="total-value">{n(datasets.data)}</span>
      </div>
      <div className="total">
        <span className="total-label">Licenses issued</span>
        <span className="total-value">{n(licenses.data)}</span>
      </div>
      <div className={`total ${leaks.data?.length ? 'alert' : ''}`}>
        <span className="total-label">Leaks traced</span>
        <span className="total-value">{n(leaks.data)}</span>
      </div>
    </aside>
  )
}

export default function App() {
  const cfg = useQuery({ queryKey: ['config'], queryFn: api.config, staleTime: Infinity })
  const { address, isConnected } = useConnection()
  const chainId = useChainId()
  const connectors = useConnectors()
  const connect = useConnect()
  const disconnect = useDisconnect()
  const switchChain = useSwitchChain()
  const [tab, setTab] = useState<Tab>('owner')

  if (cfg.isLoading)
    return (
      <div className="center">
        <Mark />
        <span className="typed">Opening case file…</span>
      </div>
    )
  if (cfg.error || !cfg.data)
    return (
      <div className="center">
        <Icon name="alert" size={30} />
        <div>
          Cannot reach the LeakTrace API. Is the backend running?
          <div className="typed muted small-text">{(cfg.error as Error)?.message}</div>
        </div>
      </div>
    )
  if (!cfg.data.leaktrace_address)
    return <div className="center">The backend has no LEAKTRACE_ADDRESS configured.</div>

  const wrongChain = isConnected && chainId !== cfg.data.chain_id
  const networkName = cfg.data.chain_id === 43113 ? 'Avalanche Fuji' : `Chain ${cfg.data.chain_id}`

  return (
    <ConfigContext.Provider value={cfg.data}>
      <header className="masthead">
        <div className="brand">
          <Mark />
          <div>
            <div className="brand-name">
              LEAK<span>TRACE</span>
            </div>
            <div className="brand-sub">Data provenance ledger · {networkName}</div>
          </div>
        </div>
        <div className="wallet">
          {isConnected ? (
            <>
              <span className="wallet-id">
                <span className="live" />
                {short(address)}
                <span className="net">{networkName}</span>
              </span>
              <button className="plain small" onClick={() => disconnect.mutate()}>
                Disconnect
              </button>
            </>
          ) : (
            <button
              onClick={() => connectors[0] && connect.mutate({ connector: connectors[0] })}
              disabled={!connectors.length}
            >
              <Icon name="wallet" size={18} />
              {connectors.length ? 'Connect wallet' : 'No wallet found'}
            </button>
          )}
        </div>
      </header>

      {connect.error && (
        <div className="banner">
          <Note kind="error">{friendlyError(connect.error)}</Note>
        </div>
      )}
      {wrongChain && (
        <div className="banner">
          <Note kind="warn">
            <span style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
              Your wallet is on another network.
              <button
                className="small"
                onClick={() => switchChain.mutate({ chainId: cfg.data.chain_id as 43113 })}
              >
                Switch to {networkName}
              </button>
            </span>
          </Note>
        </div>
      )}

      <section className="cover">
        <Print seed={cfg.data.leaktrace_address} size={300} className="cover-print" />
        <div className="cover-main">
          <div className="cover-meta">
            <span>
              File <b>LT-{cfg.data.leaktrace_address.slice(2, 8)}</b>
            </span>
            <span>
              Network <b>{networkName}</b>
            </span>
            <span>
              Classification <b>Confidential</b>
            </span>
          </div>
          <h1>
            Every copy is unique.
            <br />
            Every leak has <span className="hit">a name.</span>
          </h1>
          <p>
            License your datasets to partners and ML vendors as NFTs. Every download is{' '}
            <span className="redact d1">fingerprinted</span> to the wallet that took it, its hash is{' '}
            <span className="redact d2">written onchain</span>, and a leaked copy points straight back to{' '}
            <span className="redact d3">its source</span>.
          </p>
        </div>
        <Totals />
      </section>

      <div className="desk">
        <div>
          <nav className="folder-tabs" role="tablist">
            {TABS.map((t) => (
              <button
                key={t.key}
                role="tab"
                aria-selected={tab === t.key}
                className={tab === t.key ? 'folder-tab active' : 'folder-tab'}
                onClick={() => setTab(t.key)}
              >
                <span className="tab-no">{t.no}</span>
                <Icon name={t.icon} size={17} />
                {t.label}
              </button>
            ))}
          </nav>
          <div className="folder">
            <div className="folder-body" key={tab}>
              {!isConnected && tab !== 'leak' && (
                <div style={{ marginBottom: 14 }}>
                  <Note kind="warn">Connect a wallet to file datasets, buy licenses and download.</Note>
                </div>
              )}
              {tab === 'owner' && <OwnerPanel />}
              {tab === 'partner' && <PartnerPanel />}
              {tab === 'leak' && <LeakPanel />}
            </div>
          </div>
        </div>
        <ActivityPanel />
      </div>

      <footer>
        <span>Contract {cfg.data.leaktrace_address}</span>
        <span>
          {networkName} · USDC {short(cfg.data.usdc_address)}
        </span>
      </footer>
    </ConfigContext.Provider>
  )
}
