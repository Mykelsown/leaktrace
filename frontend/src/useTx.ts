import { useState } from 'react'
import { usePublicClient } from 'wagmi'

// Tracks one transaction from wallet prompt to final result, so the UI can show
// the user exactly where it is: waiting for approval, pending, confirmed or failed.
export type TxPhase = 'idle' | 'wallet' | 'pending' | 'confirmed' | 'failed'
export type TxState = { phase: TxPhase; hash?: `0x${string}`; error?: string; label?: string }

export function friendlyError(e: unknown): string {
  const err = e as { shortMessage?: string; message?: string; name?: string }
  if (err?.name === 'UserRejectedRequestError' || /rejected|denied/i.test(err?.message ?? ''))
    return 'You rejected the request in your wallet.'
  return err?.shortMessage ?? err?.message ?? 'Unknown error'
}

export function useTx() {
  const client = usePublicClient()
  const [state, setState] = useState<TxState>({ phase: 'idle' })

  async function run(label: string, send: () => Promise<`0x${string}`>): Promise<boolean> {
    setState({ phase: 'wallet', label })
    let hash: `0x${string}`
    try {
      hash = await send()
    } catch (e) {
      setState({ phase: 'failed', label, error: friendlyError(e) })
      return false
    }
    setState({ phase: 'pending', label, hash })
    try {
      const receipt = await client!.waitForTransactionReceipt({ hash })
      if (receipt.status !== 'success') {
        setState({ phase: 'failed', label, hash, error: 'Transaction reverted onchain.' })
        return false
      }
      setState({ phase: 'confirmed', label, hash })
      return true
    } catch (e) {
      setState({ phase: 'failed', label, hash, error: friendlyError(e) })
      return false
    }
  }

  return { state, run, reset: () => setState({ phase: 'idle' }) }
}
