import { execFileSync } from 'node:child_process'
import { mkdirSync, realpathSync, writeFileSync } from 'node:fs'
import { dirname, isAbsolute, relative, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../', import.meta.url))

function git(cwd, ...args) {
  return execFileSync('git', args, { cwd, windowsHide: true })
}

export function createProject(source, destination) {
  const base = realpathSync(source)
  const target = resolve(destination)
  const parent = realpathSync(dirname(target))
  const rel = relative(base, parent)
  if (!isAbsolute(rel) && rel !== '..' && !rel.startsWith('..' + sep)) {
    throw new Error('Создай проект за пределами шаблона.')
  }
  const commit = git(base, 'rev-parse', '--verify', 'HEAD').toString().trim()
  const state = git(base, 'show', commit + ':PROJECT.md').toString()
  if (!/^\*\*Статус:\*\* new\r?$/m.test(state) || !/^\*\*Пакет:\*\* v0\r?$/m.test(state)) {
    throw new Error('Для создания проекта нужна исходная версия шаблона new v0.')
  }
  const entries = git(base, 'ls-tree', '-rz', commit).toString().split('\0').filter(Boolean)
  const files = entries.map(entry => {
    const [meta, name] = entry.split('\t')
    const [mode, type, id] = meta.split(' ')
    if (type !== 'blob' || !['100644', '100755'].includes(mode) ||
        entry.split('\t').length !== 2 || isAbsolute(name) ||
        name.split(/[\\/]/).some(part => !part || ['.', '..', '.git'].includes(part.toLowerCase()))) {
      throw new Error('Неподдерживаемый путь в шаблоне: ' + name)
    }
    return { name, id, mode }
  })
  // mkdir без recursive исключает запись в существующий каталог.
  mkdirSync(target)
  for (const { name, id, mode } of files) {
    const path = resolve(target, name)
    mkdirSync(dirname(path), { recursive: true })
    writeFileSync(path, git(base, 'cat-file', 'blob', id), {
      flag: 'wx', mode: mode === '100755' ? 0o755 : 0o644,
    })
  }
  git(target, 'init', '-q', '-b', 'main')
  return target
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    if (process.argv.length !== 3) throw new Error('Использование: node scripts/create-project.mjs ../my-project')
    console.log('Создан отдельный проект без origin:', createProject(root, process.argv[2]))
  } catch (error) {
    console.error(error.code === 'EEXIST' ? 'Целевой каталог уже существует.' : error.message)
    process.exitCode = 1
  }
}
