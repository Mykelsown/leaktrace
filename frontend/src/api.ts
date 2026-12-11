// Thin client for the Django API. Every call throws an Error with the server's message.

const BASE = import.meta.env.VITE_API_URL ?? ''

export type AppConfig = {
  chain_id: number
  leaktrace_address: `0x${string}`
  usdc_address: `0x${string}`
  explorer_url: string
}

export type Dataset = {
  dataset_id: number
  owner: string
  content_hash: string
  name: string | null
  file_uploaded: boolean
  price: string
  license_duration: number
  active: boolean
  licenses: number
  created_tx: string
}

export type License = {
  license_id: number
  dataset_id: number
  dataset_name: string | null
  holder: string
  original_licensee: string
  expires_at: number
  expired: boolean
  revoked: boolean
  purpose: string
  price_paid: string
  downloads: number
  leaks: number
  created_tx: string
}

export type ChainEvent = { name: string; args: Record<string, unknown>; tx_hash: string; block_number: number }

export type LeakResult = {
  found: boolean
  license_id: number | null
  accessor: string | null
  matched_tokens: number
  evidence_hash: string | null
  tx_hash: string | null
  already_reported: boolean
}

export type LeakRecord = {
  license_id: number
  dataset_id: number
  accessor: string
  evidence_hash: string
  matched_tokens: number
  tx_hash: string
  created_at: string
}

export type Reconcile = {
  chain_licenses: number
  db_licenses: number
  in_sync: boolean
  issues: { license_id: number; field: string; db: unknown; chain: unknown }[]
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(BASE + path, init)
  if (!res.ok) {
    let msg = `Request failed (${res.status})`
    try {
      msg = (await res.json()).error ?? msg
    } catch {
      /* not JSON */
    }
    throw new Error(msg)
  }
  return res.json() as Promise<T>
}

export const api = {
  config: () => call<AppConfig>('/api/config'),
  datasets: () => call<{ datasets: Dataset[] }>('/api/datasets').then((r) => r.datasets),
  licenses: (q: { holder?: string; dataset_owner?: string }) =>
    call<{ licenses: License[] }>('/api/licenses?' + new URLSearchParams(q as Record<string, string>)).then(
      (r) => r.licenses,
    ),
  activity: () => call<{ events: ChainEvent[] }>('/api/activity').then((r) => r.events),
  reconcile: () => call<Reconcile>('/api/reconcile'),
  leaks: () => call<{ leaks: LeakRecord[] }>('/api/leaks').then((r) => r.leaks),

  upload: (file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    fd.append('name', file.name)
    return call<{ content_hash: `0x${string}`; name: string }>('/api/datasets/upload', { method: 'POST', body: fd })
  },

  downloadMessage: (licenseId: number, address: string) =>
    call<{ message: string; timestamp: number }>(
      `/api/licenses/${licenseId}/download-message?address=${address}`,
    ),

  download: async (licenseId: number, address: string, timestamp: number, signature: string) => {
    const res = await fetch(`${BASE}/api/licenses/${licenseId}/download`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ address, timestamp, signature }),
    })
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error ?? `Download failed (${res.status})`)
    const name = /filename="(.+)"/.exec(res.headers.get('Content-Disposition') ?? '')?.[1] ?? 'dataset.csv'
    return {
      blob: await res.blob(),
      name,
      fileHash: res.headers.get('X-File-Hash'),
      accessTx: res.headers.get('X-Access-Tx'),
    }
  },

  detect: (file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return call<LeakResult>('/api/leaks/detect', { method: 'POST', body: fd })
  },
}
