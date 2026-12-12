import test from 'node:test'
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createProject } from '../../scripts/create-project.mjs'

test('новый проект получает только файлы коммита, без истории и origin', t => {
  const base = mkdtempSync(join(tmpdir(), 'sdlc-project-'))
  t.after(() => rmSync(base, { recursive: true, force: true }))
  const source = join(base, 'template')
  const target = join(base, 'новый проект')
  const git = (cwd, ...args) => execFileSync('git', args, { cwd, encoding: 'utf8' }).trim()
  mkdirSync(source)
  git(source, 'init', '-q', '-b', 'main')
  git(source, 'config', 'core.autocrlf', 'false')
  git(source, 'remote', 'add', 'origin', 'https://example.invalid/template.git')
  for (const dir of ['.agents', '.github']) {
    mkdirSync(join(source, dir))
    writeFileSync(join(source, dir, 'readme.md'), '# Правила\n')
  }
  const state = join(source, 'PROJECT.md')
  writeFileSync(state, '**Статус:** new\n**Пакет:** v0\n')
  const commit = () => git(source, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
    '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture')
  git(source, 'add', '.')
  commit()
  writeFileSync(join(source, '.env'), 'LOCAL=1')
  writeFileSync(state, '**Статус:** draft\n**Пакет:** v1\n')
  git(source, 'add', 'PROJECT.md')
  assert.throws(() => createProject(source, join(source, 'nested')), /за пределами/)
  createProject(source, target)
  assert.equal(git(target, 'remote'), '')
  assert.equal(git(target, 'rev-list', '--all'), '')
  assert.equal(git(target, 'branch', '--show-current'), 'main')
  assert.equal(git(source, 'remote'), 'origin')
  assert.equal(existsSync(join(target, '.env')), false)
  assert.match(readFileSync(join(target, 'PROJECT.md'), 'utf8'), /new/)
  for (const dir of ['.agents', '.github']) assert.ok(existsSync(join(target, dir, 'readme.md')))
  assert.throws(() => createProject(source, target), { code: 'EEXIST' })
  commit()
  assert.throws(() => createProject(source, join(base, 'copy')), /new v0/)
})
