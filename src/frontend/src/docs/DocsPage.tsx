import { useEffect, useMemo } from 'react'
import type { AppView } from '../components/layout/navConfig'
import type { NavGroupConfig, NavItemConfig } from '../components/layout/navConfig'
import {
  DB_CONNECTION,
  DB_TABLES,
  GENERAL_DOC,
  TOOL_DOCS,
  findModuleDoc,
  findTable,
  findToolDoc,
} from './toolDocs'
import type { DocTable, ToolDoc } from './toolDocs'
import { groupOf, groupsForScope, itemOf, tableIdsFor } from './docsScope'
import type { DocsScope } from './docsScope'
import { downloadDocs } from './docsMarkdown'

export type { DocsScope } from './docsScope'

interface DocsPageProps {
  scope: DocsScope
  active: boolean
  onScopeChange: (scope: DocsScope) => void
  onBack: () => void
  onOpenTool: (view: AppView) => void
}

function anchorId(prefix: string, key: string): string {
  return `${prefix}-${key.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`
}

function jumpTo(id: string) {
  document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function TableDetail({ table, why }: { table: DocTable; why?: string }) {
  return (
    <li className="docs-table-ref">
      <div className="docs-table-ref__name">
        <code>{table.name}</code>
        <span>{table.kind}</span>
      </div>
      {why && <div className="docs-table-ref__why">{why}</div>}
      <div className="docs-table-ref__meta">
        Columns used: {table.columns}. Table name: {table.source}.
      </div>
    </li>
  )
}

function ToolDocCard({ item, doc, onOpenTool }: { item: NavItemConfig; doc: ToolDoc | undefined; onOpenTool: (view: AppView) => void }) {
  if (!doc) {
    return (
      <article className="docs-tool" id={anchorId('doc-tool', item.view)}>
        <div className="docs-tool__head">
          <h3>{item.label}</h3>
        </div>
        <p className="docs-muted">This tool has no documentation yet.</p>
      </article>
    )
  }

  return (
    <article className="docs-tool" id={anchorId('doc-tool', item.view)}>
      <div className="docs-tool__head">
        <div>
          <h3>
            {item.label}
            {item.badge && <span className="app-sidebar__badge">{item.badge}</span>}
          </h3>
          <code className="docs-endpoint">{doc.endpoint}</code>
        </div>
        <button type="button" className="docs-open-btn" onClick={() => onOpenTool(doc.view)}>
          Open tool →
        </button>
      </div>

      <p className="docs-what">{doc.what}</p>

      <h4>Prerequisites</h4>
      {doc.before.length > 0 && (
        <ul className="docs-list">
          {doc.before.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
      {doc.tables.length > 0 ? (
        <div className="docs-db">
          <div className="docs-db__title">Database tables needed</div>
          <p className="docs-db__intro">
            The backend must be able to reach the database (HOST, PORT, DB, USER and PASSWORD set), and these tables must hold data for the
            states you run:
          </p>
          <ul className="docs-table-refs">
            {doc.tables.map((ref) => {
              const table = findTable(ref.id)
              return table ? <TableDetail key={ref.id} table={table} why={ref.why} /> : null
            })}
          </ul>
        </div>
      ) : (
        <p className="docs-muted">No database tables are needed: this tool works only from the files you upload.</p>
      )}

      <h4>How to use</h4>
      <ol className="docs-steps">
        {doc.steps.map((step) => (
          <li key={step}>{step}</li>
        ))}
      </ol>

      <h4>Inputs</h4>
      <div className="docs-table-wrap">
        <table className="docs-table">
          <thead>
            <tr>
              <th>Input</th>
              <th>Needed</th>
              <th>Details</th>
            </tr>
          </thead>
          <tbody>
            {doc.inputs.map((input) => (
              <tr key={input.name}>
                <td>{input.name}</td>
                <td>{input.required ? 'Yes' : 'Optional'}</td>
                <td>{input.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h4>Output</h4>
      <ul className="docs-list">
        {doc.outputs.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>

      {doc.notes.length > 0 && (
        <>
          <h4>Good to know</h4>
          <ul className="docs-list">
            {doc.notes.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </>
      )}
    </article>
  )
}

function ConnectionCard() {
  return (
    <div className="docs-callout">
      <h4>Database connection</h4>
      <p>{DB_CONNECTION.summary}</p>
      <p>{DB_CONNECTION.naming}</p>
      <p>{DB_CONNECTION.local}</p>
    </div>
  )
}

function TablesSection({ tableIds }: { tableIds: string[] }) {
  const tables = DB_TABLES.filter((table) => tableIds.includes(table.id))
  return (
    <section className="docs-section" id="doc-tables">
      <h2>Database tables</h2>
      <ConnectionCard />
      <div className="docs-table-wrap">
        <table className="docs-table">
          <thead>
            <tr>
              <th>Table</th>
              <th>What it holds</th>
              <th>Columns used</th>
              <th>Used by</th>
            </tr>
          </thead>
          <tbody>
            {tables.map((table) => {
              const users = TOOL_DOCS.filter((doc) => doc.tables.some((ref) => ref.id === table.id)).map(
                (doc) => itemOf(doc.view)?.label ?? doc.view,
              )
              return (
                <tr key={table.id}>
                  <td>
                    <code>{table.name}</code>
                    <div className="docs-muted">{table.kind}</div>
                    <div className="docs-muted">{table.source}</div>
                  </td>
                  <td>{table.holds}</td>
                  <td>{table.columns}</td>
                  <td>{users.join(', ') || '—'}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </section>
  )
}

/**
 * Documentation — how to use every tool and which database tables it needs. The content is data
 * (docs/toolDocs.ts); this page only lays out the part of it that matches the scope.
 */
export default function DocsPage({ scope, active, onScopeChange, onBack, onOpenTool }: DocsPageProps) {
  // A new scope starts at the top of the page.
  useEffect(() => {
    if (!active) return
    document.querySelector('.app-main')?.scrollTo({ top: 0 })
  }, [scope, active])

  const moduleGroups: NavGroupConfig[] = useMemo(() => groupsForScope(scope), [scope])
  const tableIds = useMemo(
    () => tableIdsFor(moduleGroups, (view) => findToolDoc(view)?.tables ?? []),
    [moduleGroups],
  )

  const toolGroup = scope.kind === 'tool' ? groupOf(scope.view) : undefined
  const toolItem = scope.kind === 'tool' ? itemOf(scope.view) : undefined

  return (
    <div className="docs">
      <div className="docs-bar">
        <button type="button" className="link-btn" onClick={onBack}>
          ← Back
        </button>
        <nav className="docs-crumbs" aria-label="Documentation scope">
          <button
            type="button"
            className={`docs-crumb${scope.kind === 'all' ? ' docs-crumb--on' : ''}`}
            onClick={() => onScopeChange({ kind: 'all' })}
          >
            All documentation
          </button>
          {scope.kind === 'module' && <span className="docs-crumb docs-crumb--on">{scope.module}</span>}
          {scope.kind === 'tool' && toolGroup && (
            <button type="button" className="docs-crumb" onClick={() => onScopeChange({ kind: 'module', module: toolGroup.label })}>
              {toolGroup.label}
            </button>
          )}
          {scope.kind === 'tool' && <span className="docs-crumb docs-crumb--on">{toolItem?.label ?? scope.view}</span>}
        </nav>
        <div className="docs-actions">
          <button type="button" className="docs-open-btn" onClick={() => downloadDocs(scope)}>
            ↓ Download (.md)
          </button>
          <button type="button" className="docs-open-btn" onClick={() => window.print()}>
            Print / Save as PDF
          </button>
        </div>
      </div>

      <div className="docs-layout">
        <aside className="docs-index" aria-label="Documentation index">
          <div className="docs-index__title">On this page</div>
          {scope.kind === 'all' && (
            <button type="button" className="docs-index__link" onClick={() => jumpTo('doc-general')}>
              Before you begin
            </button>
          )}
          {moduleGroups.map((group) => (
            <div key={group.label} className="docs-index__group">
              {scope.kind !== 'tool' && (
                <button type="button" className="docs-index__module" onClick={() => jumpTo(anchorId('doc-module', group.label))}>
                  {group.label}
                </button>
              )}
              {group.items.map((item) => (
                <button
                  key={item.view}
                  type="button"
                  className="docs-index__link"
                  onClick={() => jumpTo(anchorId('doc-tool', item.view))}
                >
                  {item.label}
                </button>
              ))}
            </div>
          ))}
          {scope.kind !== 'tool' && tableIds.length > 0 && (
            <button type="button" className="docs-index__module" onClick={() => jumpTo('doc-tables')}>
              Database tables
            </button>
          )}
          {scope.kind !== 'all' && (
            <button type="button" className="docs-index__all" onClick={() => onScopeChange({ kind: 'all' })}>
              Show all documentation
            </button>
          )}
          {scope.kind === 'tool' && toolGroup && (
            <button
              type="button"
              className="docs-index__all"
              onClick={() => onScopeChange({ kind: 'module', module: toolGroup.label })}
            >
              Show the {toolGroup.label} module
            </button>
          )}
        </aside>

        <div className="docs-content">
          {scope.kind === 'all' && (
            <section className="docs-section" id="doc-general">
              <h2>{GENERAL_DOC.title}</h2>
              <ul className="docs-list">
                {GENERAL_DOC.points.map((point) => (
                  <li key={point}>{point}</li>
                ))}
              </ul>
            </section>
          )}

          {moduleGroups.map((group) => {
            const moduleDoc = findModuleDoc(group.label)
            return (
              <section key={group.label} className="docs-section" id={anchorId('doc-module', group.label)}>
                {scope.kind !== 'tool' && (
                  <>
                    <h2>{group.label}</h2>
                    {moduleDoc && (
                      <div className="docs-module-intro">
                        <p>{moduleDoc.overview}</p>
                        <p>
                          <b>Typical order.</b> {moduleDoc.workflow}
                        </p>
                      </div>
                    )}
                  </>
                )}
                {group.items.map((item) => (
                  <ToolDocCard key={item.view} item={item} doc={findToolDoc(item.view)} onOpenTool={onOpenTool} />
                ))}
              </section>
            )
          })}

          {scope.kind !== 'tool' && tableIds.length > 0 && <TablesSection tableIds={tableIds} />}
        </div>
      </div>
    </div>
  )
}
