import { createConfig, http } from 'wagmi'
import { avalancheFuji, foundry } from 'wagmi/chains'
import { injected } from 'wagmi/connectors'

export const config = createConfig({
  chains: [avalancheFuji, foundry],
  connectors: [injected()],
  transports: {
    [avalancheFuji.id]: http(import.meta.env.VITE_FUJI_RPC_URL ?? 'https://avalanche-fuji-c-chain-rpc.publicnode.com'),
    [foundry.id]: http(),
  },
})

declare module 'wagmi' {
  interface Register {
    config: typeof config
  }
}
