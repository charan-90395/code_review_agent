import { useCallback, useEffect, useState } from 'react'

export function useSamples({ apiBaseUrl = '', backendStatus }) {
  const [samples, setSamples] = useState([])
  const [samplesLoading, setSamplesLoading] = useState(true)
  const [samplesError, setSamplesError] = useState(null)
  const [selectedSampleId, setSelectedSampleId] = useState('')
  const [sampleContentLoading, setSampleContentLoading] = useState(false)

  useEffect(() => {
    let cancelled = false

    async function loadSamples() {
      try {
        const res = await fetch(`${apiBaseUrl}/samples`)
        if (!cancelled) {
          if (res.ok) {
            const list = await res.json()
            setSamples(Array.isArray(list) ? list : [])
            setSamplesError(null)
          } else {
            setSamplesError('Could not load demo samples from the backend.')
          }
        }
      } catch {
        if (!cancelled) {
          setSamplesError('Could not connect to backend to load samples.')
        }
      } finally {
        if (!cancelled) {
          setSamplesLoading(false)
        }
      }
    }

    loadSamples()
    return () => {
      cancelled = true
    }
  }, [apiBaseUrl])

  const selectSample = useCallback(
    async (sampleId) => {
      setSelectedSampleId(sampleId)
      if (!sampleId) {
        return null
      }

      setSampleContentLoading(true)
      setSamplesError(null)
      try {
        const res = await fetch(
          `${apiBaseUrl}/samples/${encodeURIComponent(sampleId)}`,
        )
        if (!res.ok) {
          throw new Error(`HTTP ${res.status}`)
        }
        return await res.json()
      } catch {
        setSamplesError(`Failed to load sample "${sampleId}".`)
        return null
      } finally {
        setSampleContentLoading(false)
      }
    },
    [apiBaseUrl],
  )

  const clearSelectedSample = useCallback(() => {
    setSelectedSampleId('')
  }, [])

  const effectiveLoading =
    backendStatus === 'disconnected' ? false : samplesLoading
  const effectiveError =
    backendStatus === 'disconnected'
      ? samplesError || 'Backend is disconnected; demo samples unavailable.'
      : samplesError

  return {
    samples,
    samplesLoading: effectiveLoading,
    samplesError: effectiveError,
    selectedSampleId,
    sampleContentLoading,
    selectSample,
    clearSelectedSample,
  }
}
