import { createContext, useContext } from 'react'
import type { AppConfig } from './api'

export const ConfigContext = createContext<AppConfig | null>(null)

export function useAppConfig(): AppConfig {
  const cfg = useContext(ConfigContext)
  if (!cfg) throw new Error('Config not loaded')
  return cfg
}

export const USDC_DECIMALS = 6

export const ERC20_ABI = [
  {
    type: 'function',
    name: 'approve',
    stateMutability: 'nonpayable',
    inputs: [
      { name: 'spender', type: 'address' },
      { name: 'amount', type: 'uint256' },
    ],
    outputs: [{ type: 'bool' }],
  },
  {
    type: 'function',
    name: 'allowance',
    stateMutability: 'view',
    inputs: [
      { name: 'owner', type: 'address' },
      { name: 'spender', type: 'address' },
    ],
    outputs: [{ type: 'uint256' }],
  },
  {
    type: 'function',
    name: 'balanceOf',
    stateMutability: 'view',
    inputs: [{ name: 'owner', type: 'address' }],
    outputs: [{ type: 'uint256' }],
  },
] as const

export const short = (a?: string | null) => (a ? `${a.slice(0, 6)}...${a.slice(-4)}` : '')

/** Zero-padded ledger number, like a case file entry: No.007 */
export const no = (n: number) => `No.${String(n).padStart(3, '0')}`
