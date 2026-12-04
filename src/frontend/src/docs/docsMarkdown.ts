import {
  DB_CONNECTION,
  DB_TABLES,
  GENERAL_DOC,
  TOOL_DOCS,
  findModuleDoc,
  findTable,
  findToolDoc,
} from './toolDocs'
import { groupsForScope, itemOf, tableIdsFor } from './docsScope'
import type { DocsScope } from './docsScope'

// The same documentation as the page, as one Markdown file for the scope on screen (all, a module, or a tool).

function slug(text: string): string {
  return text.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '')
}

export function docsFileName(scope: DocsScope): string {
  if (scope.kind === 'module') return `sda-toolbox-docs-${slug(scope.module)}.md`
  if (scope.kind === 'tool') return `sda-toolbox-docs-${slug(itemOf(scope.view)?.label ?? scope.view)}.md`
  return 'sda-toolbox-docs.md'
}

function cell(text: string): string {
  return text.replace(/\|/g, '\\|').replace(/\n/g, ' ')
}

export function docsToMarkdown(scope: DocsScope): string {
  const groups = groupsForScope(scope)
  const lines: string[] = []
  const title =
    scope.kind === 'tool'
      ? `SDA Toolbox — ${itemOf(scope.view)?.label ?? 'Tool'}`
      : scope.kind === 'module'
        ? `SDA Toolbox — ${scope.module} module`
        : 'SDA Toolbox — Documentation'
  lines.push(`# ${title}`, '')

  if (scope.kind === 'all') {
    lines.push(`## ${GENERAL_DOC.title}`, '')
    for (const point of GENERAL_DOC.points) lines.push(`- ${point}`)
    lines.push('')
  }

  for (const group of groups) {
    if (scope.kind !== 'tool') {
      const moduleDoc = findModuleDoc(group.label)
      lines.push(`## ${group.label}`, '')
      if (moduleDoc) lines.push(moduleDoc.overview, '', `**Typical order.** ${moduleDoc.workflow}`, '')
    }
    const toolLevel = scope.kind === 'tool' ? '##' : '###'
    const sub = scope.kind === 'tool' ? '###' : '####'
    for (const item of group.items) {
      const doc = findToolDoc(item.view)
      lines.push(`${toolLevel} ${item.label}`, '')
      if (!doc) {
        lines.push('This tool has no documentation yet.', '')
        continue
      }
      lines.push(`\`${doc.endpoint}\``, '', doc.what, '', `${sub} Prerequisites`, '')
      for (const line of doc.before) lines.push(`- ${line}`)
      if (doc.tables.length > 0) {
        lines.push(
          `- Database: the backend must be able to reach the database (HOST, PORT, DB, USER and PASSWORD set), and these tables must hold data for the states you run:`,
        )
        for (const ref of doc.tables) {
          const table = findTable(ref.id)
          if (table) lines.push(`  - \`${table.name}\` [${table.kind}] — ${ref.why} Columns used: ${table.columns}.`)
        }
      } else {
        lines.push('- No database tables are needed: this tool works only from the files you upload.')
      }
      lines.push('', `${sub} How to use`, '')
      doc.steps.forEach((step, i) => lines.push(`${i + 1}. ${step}`))
      lines.push('', `${sub} Inputs`, '', '| Input | Needed | Details |', '| --- | --- | --- |')
      for (const input of doc.inputs) lines.push(`| ${cell(input.name)} | ${input.required ? 'Yes' : 'Optional'} | ${cell(input.detail)} |`)
      lines.push('', `${sub} Output`, '')
      for (const line of doc.outputs) lines.push(`- ${line}`)
      if (doc.notes.length > 0) {
        lines.push('', `${sub} Good to know`, '')
        for (const line of doc.notes) lines.push(`- ${line}`)
      }
      lines.push('')
    }
  }

  if (scope.kind !== 'tool') {
    const ids = tableIdsFor(groups, (view) => findToolDoc(view)?.tables ?? [])
    const tables = DB_TABLES.filter((table) => ids.includes(table.id))
    if (tables.length > 0) {
      lines.push('## Database tables', '', DB_CONNECTION.summary, '', DB_CONNECTION.naming, '', DB_CONNECTION.local, '')
      lines.push('| Table | What it holds | Columns used | Used by |', '| --- | --- | --- | --- |')
      for (const table of tables) {
        const users = TOOL_DOCS.filter((doc) => doc.tables.some((ref) => ref.id === table.id)).map(
          (doc) => itemOf(doc.view)?.label ?? doc.view,
        )
        lines.push(
          `| \`${table.name}\` — ${cell(table.kind)}; ${cell(table.source)} | ${cell(table.holds)} | ${cell(table.columns)} | ${cell(users.join(', ') || '—')} |`,
        )
      }
      lines.push('')
    }
  }

  return lines.join('\n')
}

export function downloadDocs(scope: DocsScope): void {
  const blob = new Blob([docsToMarkdown(scope)], { type: 'text/markdown;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = docsFileName(scope)
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}
