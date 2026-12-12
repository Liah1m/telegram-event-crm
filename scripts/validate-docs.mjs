import { readFileSync, readdirSync } from 'node:fs'
import { posix, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const core = [
  'docs/product/product.md', 'docs/system/system-overview.md',
  'docs/architecture/architecture.md', 'docs/glossary/glossary.md',
]
const required = [
  ...core, 'README.md', 'AGENTS.md', 'PROJECT.md', 'docs/AGENTS.md',
  'docs/architecture/decisions/README.md', 'docs/architecture/decisions/_template.md',
  'specs/README.md', 'specs/AGENTS.md', 'specs/_template/spec.md',
  'specs/_template/plan.md', 'specs/_template/tasks.md',
  '.agents/workflows/initialize-project.md',
]

function inventory(root, dir = '.', files = new Set()) {
  for (const entry of readdirSync(resolve(root, dir), { withFileTypes: true })) {
    if (entry.isDirectory() && (entry.name === '.venv' || (dir === '.' && entry.name === '.local'))) continue
    if (['.git', 'node_modules', 'coverage', 'dist', 'build'].includes(entry.name)) continue
    const name = posix.join(dir, entry.name)
    if (entry.isSymbolicLink()) continue
    files.add(entry.isDirectory() ? name + '/' : name)
    if (entry.isDirectory()) inventory(root, name, files)
  }
  return files
}

function checkLinks(file, body, files, errors) {
  let fence
  let level = 0
  for (const [index, line] of body.split(/\r?\n/).entries()) {
    const marker = line.match(/^ {0,3}(\x60{3,}|~{3,})/)?.[1]
    if (fence) {
      if (marker?.startsWith(fence) && line.trim() === marker) fence = undefined
      continue
    }
    if (marker) {
      fence = marker
      continue
    }
    const where = file + ':' + (index + 1)
    const heading = line.match(/^(#{1,6})\s/)?.[1].length
    if (heading) {
      if (heading > level + 1) errors.push(where + ' пропущен уровень заголовка')
      level = heading
    }
    const prose = line.replace(/\x60[^\x60]*\x60/g, '')
    for (const [, href] of prose.matchAll(/\]\(([^)\s]+)(?:\s+"[^"]*")?\)/g)) {
      if (/^(?:[a-z][\w+.-]*:|#|\/\/)/i.test(href)) continue
      const path = href.split(/[?#]/)[0]
      let target
      try {
        target = posix.join(posix.dirname(file), decodeURIComponent(path)).replace(/\/$/, '')
      } catch {
        errors.push(where + ' неверная кодировка ссылки ' + href)
        continue
      }
      if (path.startsWith('/') || (target !== '.' && !files.has(target) && !files.has(target + '/'))) {
        errors.push(where + ' неверная ссылка ' + href)
      }
    }
  }
}

function field(body, name) {
  return body.split(/\r?\n/).find(line => line.replace(/^- /, '').startsWith('**' + name + ':**'))
    ?.split(':**')[1].trim()
}

function rows(body, heading) {
  const section = heading ? (body.split('## ' + heading)[1]?.split(/^## /m)[0] ?? '') : body
  return section.split(/\r?\n/).filter(line => line.startsWith('|')).slice(2)
    .map(line => line.split('|').slice(1, -1).map(cell => cell.trim()))
}

function checkProject(docs, errors) {
  const project = docs.get('PROJECT.md') ?? ''
  const state = field(project, 'Статус')
  const version = field(project, 'Пакет')
  const fail = message => errors.push('PROJECT.md ' + message)
  if (!['new', 'draft', 'review', 'approved'].includes(state)) fail('неверный статус')
  if (state === 'new' ? version !== 'v0' : !/^v[1-9]\d*$/.test(version)) fail('неверная версия пакета')
  const next = project.split(/^## Продолжение\s*$/m)[1]?.split(/^## /m)[0].trim()
  if (!next) fail('заполни раздел «Продолжение»')
  if (!['review', 'approved'].includes(state)) return

  const decisions = rows(project, 'История решений пользователя')
  const accepted = new Set(decisions.filter(([, scope, reason]) => scope && reason).map(row => row[0]))
  const revisions = new Map()
  for (const [link, revision, scope, reason] of rows(project, 'Решения по функциям')) {
    const file = link?.match(/^\[[^\]]+\]\((specs\/(?!_template\/).+\/spec\.md)\)$/)?.[1]
    if (!docs.has(file) || !/^v[1-9]\d*$/.test(revision) || !scope || !reason) {
      fail('неполное решение по функции ' + link)
      continue
    }
    const number = Number(revision.slice(1))
    if (number <= (revisions.get(file) ?? 0)) fail('повтор или откат ревизии ' + file)
    if (number > Number(field(docs.get(file), 'Ревизия')?.slice(1))) fail('решение опережает ревизию ' + file)
    revisions.set(file, number)
  }
  const members = new Set()
  for (const [link, subject, status] of rows(project, 'Состав текущего пакета')) {
    const file = link?.match(/^\[[^\]]+\]\(([^)]+)\)$/)?.[1]
    if (!subject || !docs.has(file) || /(^|\/)(_template|examples)(\/|\.|$)/.test(file)) {
      fail('неверный документ пакета ' + link)
      continue
    }
    if (members.has(file)) fail('повтор документа ' + file)
    members.add(file)
    const docState = field(docs.get(file), 'Статус')
    const approval = status?.match(/^approved (v[1-9]\d*)$/)?.[1]
    const carried = approval && accepted.has(approval) && Number(approval.slice(1)) < Number(version?.slice(1))
    if (state === 'review' && !carried && file.endsWith('/spec.md') &&
        ['agreed', 'in-progress', 'done'].includes(docState)) {
      fail('функция активирована до утверждения пакета ' + file)
    }
    if (state === 'approved' && file.endsWith('/spec.md') && docState === 'draft') {
      fail('в утверждённом пакете черновик ' + file)
    }
    if (state === 'approved' && file.startsWith('docs/architecture/decisions/') && docState === 'proposed') {
      fail('не принято решение ' + file)
    }
    if (status === 'pending' && state === 'review') continue
    if (!approval || !accepted.has(approval) || Number(approval.slice(1)) > Number(version?.slice(1))) {
      fail('нет подтверждения для ' + file)
    }
  }
  for (const file of core) {
    if (!members.has(file)) fail('в пакете отсутствует ' + file)
    if (state === 'approved' && field(docs.get(file) ?? '', 'Статус') !== 'approved') {
      fail('не утверждён документ ' + file)
    }
  }
  if (state === 'approved' && !accepted.has(version)) fail('нет решения по текущему пакету')
}

function checkWork(docs, errors) {
  for (const [file, body] of docs) {
    if (!/^specs\/(?!_template\/).+\/spec\.md$/.test(file)) continue
    const status = field(body, 'Статус')
    if (!['in-progress', 'done'].includes(status)) continue
    for (const name of ['plan.md', 'tasks.md']) {
      const path = posix.join(posix.dirname(file), name)
      const work = docs.get(path)
      if (work === undefined) continue // Для небольшой правки план и задачи необязательны.
      const revision = work.match(/ревизия\s+(v\d+)\b/i)?.[1]
      if (revision !== field(body, 'Ревизия')) errors.push(path + ' ревизия не совпадает с ' + file)
      if (name !== 'tasks.md') continue
      const tasks = rows(work.split(/^## /m)[0])
      if (!tasks.length) errors.push(path + ' нет задач')
      for (const [id, , , , task, result] of tasks) {
        const where = path + ' ' + id
        if (!['todo', 'in-progress', 'blocked', 'done'].includes(task)) errors.push(where + ' неверный статус задачи')
        if (status === 'done' && task !== 'done') errors.push(where + ' незавершённая задача')
        if (task === 'done' && !result) errors.push(where + ' нет результата проверки')
        if (task === 'blocked' && !result) errors.push(where + ' нет причины блокировки')
      }
    }
  }
}

export function validate(root) {
  const errors = []
  const files = inventory(root)
  const docs = new Map()
  for (const file of files) {
    if (!file.endsWith('.md')) continue
    const body = readFileSync(resolve(root, file), 'utf8')
    docs.set(file, body)
    checkLinks(file, body, files, errors)
    if (/^specs\/(?!_template\/).+\/spec\.md$/.test(file)) {
      const status = field(body, 'Статус')
      if (!['draft', 'agreed', 'in-progress', 'done', 'cancelled'].includes(status)) {
        errors.push(file + ' неверный статус функции')
      }
      if (!/^v[1-9]\d*$/.test(field(body, 'Ревизия'))) errors.push(file + ' неверная ревизия')
      const reason = field(body, 'Основание согласования')
      if (['agreed', 'in-progress', 'done'].includes(status) && (!reason || reason === 'ожидается')) {
        errors.push(file + ' нет основания согласования')
      }
    }
    if (/^docs\/architecture\/decisions\/\d+-.*\.md$/.test(file) &&
        !['proposed', 'accepted', 'rejected', 'superseded'].includes(field(body, 'Статус'))) {
      errors.push(file + ' неверный статус ADR')
    }
  }
  for (const file of required) if (!docs.has(file)) errors.push('Отсутствует ' + file)
  checkProject(docs, errors)
  checkWork(docs, errors)
  return errors
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const errors = validate(process.cwd())
  if (errors.length) {
    console.error(errors.join('\n'))
    process.exitCode = 1
  } else console.log('Проверка документации пройдена.')
}
