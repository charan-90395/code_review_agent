import { useEffect, useState } from 'react'

const DEFAULT_MAX_CODE_CHARS = 20000

export function useBackendStatus(apiBaseUrl = '') {
  const [backendStatus, setBackendStatus] = useState('checking')
  const [llmMode, setLlmMode] = useState(null)
  const [modelName, setModelName] = useState('')
  const [maxCodeChars, setMaxCodeChars] = useState(DEFAULT_MAX_CODE_CHARS)

  useEffect(() => {
    let cancelled = false

    async function loadStatus() {
      try {
        const healthRes = await fetch(`${apiBaseUrl}/health`)
        if (!healthRes.ok) {
          throw new Error(`HTTP ${healthRes.status}`)
        }
        const healthData = await healthRes.json()
        const isConnected = healthData?.status === 'ok'
        if (!cancelled) {
          setBackendStatus(isConnected ? 'connected' : 'disconnected')
        }

        if (isConnected) {
          const configRes = await fetch(`${apiBaseUrl}/config/status`)
          if (configRes.ok && !cancelled) {
            const cfg = await configRes.json()
            setLlmMode(cfg.mock_mode ? 'mock' : 'live')
            setModelName(cfg.model || '')
            if (typeof cfg.max_code_chars === 'number') {
              setMaxCodeChars(cfg.max_code_chars)
            }
          }
        }
      } catch {
        if (!cancelled) {
          setBackendStatus('disconnected')
          setLlmMode(null)
        }
      }
    }

    loadStatus()
    return () => {
      cancelled = true
    }
  }, [apiBaseUrl])

  return { backendStatus, llmMode, modelName, maxCodeChars }
}
