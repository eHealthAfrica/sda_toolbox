import { useState } from 'react'
import type { FormEvent } from 'react'
import type { AdminStandardizeFormInput } from '../../types/mlosAdmin'
import FileDropzone from '../common/FileDropzone'

interface AdminStandardizeFormProps {
  onSubmit: (input: AdminStandardizeFormInput) => void
  submitting: boolean
}

export default function AdminStandardizeForm({ onSubmit, submitting }: AdminStandardizeFormProps) {
  const [mlosFile, setMlosFile] = useState<File | null>(null)
  const [formError, setFormError] = useState<string | null>(null)

  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    if (!mlosFile) {
      setFormError('An MLoS settlement list file is required.')
      return
    }
    setFormError(null)
    onSubmit({ mlosFile })
  }

  return (
    <form
      onSubmit={handleSubmit}
      style={{
        background: 'var(--color-surface)',
        border: '1px solid var(--color-border)',
        borderRadius: 'var(--radius-lg)',
        boxShadow: 'var(--shadow-sm)',
        padding: 20,
        display: 'grid',
        gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))',
        gap: 24,
        marginBottom: 24,
      }}
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
        <FileDropzone
          label="Settlement list (MLoS file) *"
          accept=".csv,.xlsx,.xls,.gpkg,.sqlite,.kml,.kmz"
          file={mlosFile}
          onChange={setMlosFile}
        />
        <div style={{ fontSize: 10.5, color: 'var(--color-text-muted)' }}>
          Needs state, LGA, ward and settlement name columns. The state names must be spelled in full (Akwa Ibom, not AKS)
          to be found in the ward boundary.
        </div>
      </div>

      <div style={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'flex-end' }}>
        <button
          type="submit"
          disabled={submitting}
          style={{
            background: submitting ? 'var(--color-text-muted)' : 'var(--color-primary)',
            color: '#fff',
            border: 'none',
            borderRadius: 'var(--radius-md)',
            padding: '9px 20px',
            fontSize: 13,
            fontWeight: 600,
            cursor: submitting ? 'default' : 'pointer',
          }}
        >
          {submitting ? 'Standardizing…' : 'Standardize admin names'}
        </button>
      </div>

      {formError && (
        <div style={{ gridColumn: '1 / -1', color: 'var(--color-critical)', fontSize: 12 }}>{formError}</div>
      )}
    </form>
  )
}
