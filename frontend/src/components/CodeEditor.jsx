import { lazy, Suspense } from 'react'

const LazyCodeMirrorView = lazy(() => import('./CodeMirrorView'))

export function CodeEditor({
  code,
  onChange,
  language = 'python',
  mode = 'code',
  theme = 'light',
  disabled = false,
  placeholder = '',
  ariaLabel = 'Source code',
  findings = [],
  highlightedRange = null,
  onSelectFinding,
}) {
  return (
    <div className="editor-frame">
      <Suspense
        fallback={
          <textarea
            id="code-editor"
            className="code-textarea"
            aria-label={ariaLabel}
            value={code}
            disabled={disabled}
            onChange={(e) => onChange?.(e.target.value)}
            placeholder={placeholder}
            spellCheck={false}
          />
        }
      >
        <LazyCodeMirrorView
          code={code}
          onChange={onChange}
          language={language}
          mode={mode}
          theme={theme}
          disabled={disabled}
          placeholder={placeholder}
          ariaLabel={ariaLabel}
          findings={findings}
          highlightedRange={highlightedRange}
          onSelectFinding={onSelectFinding}
        />
      </Suspense>
    </div>
  )
}
