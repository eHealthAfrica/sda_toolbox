import { useState } from 'react'
import type { FormEvent } from 'react'
import FileDropzone from '../common/FileDropzone'

interface ValidateDipFormProps {
  onSubmit: (settlementsFile: File, teamAllocationFile: File | null) => void
  submitting: boolean
}

// Upload form for POST /dip/validator — the compiled DIP (settlements_file, required) and the ward Team Allocation
// file (team_allocation_file, optional: without it the DIP is reviewed on its own, with no checks against the allocation).
export default function ValidateDipForm({ onSubmit, submitting }: ValidateDipFormProps) {
  const [settlementsFile, setSettlementsFile] = useState<File | null>(null)
  const [teamAllocationFile, setTeamAllocationFile] = useState<File | null>(null)

  function handleSubmit(event: FormEvent) {
    event.preventDefault()
    if (!settlementsFile) return
    onSubmit(settlementsFile, teamAllocationFile)
  }

  const canSubmit = !!settlementsFile && !submitting

  return (
    <form
      onSubmit={handleSubmit}
      style={{
        background: 'var(--color-surface)',
        border: '1px solid var(--color-border)',
        borderRadius: 'var(--radius-lg)',
        boxShadow: 'var(--shadow-sm)',
        padding: '16px 18px',
        marginBottom: 16,
      }}
    >
      <h2 style={{ fontSize: 13, margin: '0 0 3px' }}>Run settings</h2>
      <div style={{ fontSize: 11.5, color: 'var(--color-text-muted)', marginBottom: 12 }}>
        Upload the compiled DIP. The ward Team Allocation file is optional: add it to also check team counts and team codes
        against the allocation; without it only each team's activity days are reviewed.
      </div>
      <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
        <FileDropzone
          label="Compiled DIP (.csv / .xlsx)"
          accept=".csv,.xlsx,.xls"
          file={settlementsFile}
          onChange={setSettlementsFile}
          fillWidth
        />
        <FileDropzone
          label="Team allocation (.xlsx / .csv) — optional"
          accept=".csv,.xlsx,.xls"
          file={teamAllocationFile}
          onChange={setTeamAllocationFile}
          fillWidth
        />
      </div>
      <button
        type="submit"
        disabled={!canSubmit}
        style={{
          background: 'var(--color-primary)',
          color: '#fff',
          border: 'none',
          borderRadius: 'var(--radius-md)',
          padding: '9px 20px',
          fontSize: 12.5,
          fontWeight: 600,
          cursor: canSubmit ? 'pointer' : 'default',
          opacity: canSubmit ? 1 : 0.6,
          marginTop: 14,
        }}
      >
        {submitting ? 'Validating…' : 'Run Validation ▸'}
      </button>
    </form>
  )
}
