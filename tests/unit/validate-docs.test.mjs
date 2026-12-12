import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { tmpdir } from 'node:os'
import { validate } from '../../scripts/validate-docs.mjs'

const core = ['docs/product/product.md', 'docs/system/system-overview.md',
  'docs/architecture/architecture.md', 'docs/glossary/glossary.md']
const spec = 'specs/booking/spec.md'
const adr = 'docs/architecture/decisions/0001-storage.md'
const members = [...core, spec, adr]

function fixture(t) {
  const root = mkdtempSync(join(tmpdir(), 'sdlc-test-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  function write(file, body) {
    const path = join(root, file)
    mkdirSync(dirname(path), { recursive: true })
    writeFileSync(path, body)
  }
  for (const file of ['README.md', 'AGENTS.md', 'docs/AGENTS.md', 'specs/README.md',
    'specs/AGENTS.md', 'specs/_template/spec.md', 'specs/_template/plan.md',
    'specs/_template/tasks.md', '.agents/workflows/initialize-project.md',
    'docs/architecture/decisions/README.md', 'docs/architecture/decisions/_template.md']) {
    write(file, '# Документ')
  }
  function stage(state, version, approved = [], history = [], local = []) {
    const ready = state === 'approved'
    for (const file of core) write(file, '**Статус:** ' + (ready ? 'approved' : 'draft'))
    if (state !== 'new') {
      write(spec, [
        '# Запись на приём', '- **Статус:** ' + (ready ? 'agreed' : 'draft'),
        '- **Ревизия:** v1', '- **Основание согласования:** ' + (ready ? version : 'ожидается'),
      ].join('\n'))
      write(adr, '**Статус:** ' + (ready ? 'accepted' : 'proposed'))
    }
    const rows = ['review', 'approved'].includes(state) ? members : []
    write('PROJECT.md', [
      '# Состояние проекта', '**Статус:** ' + state, '**Пакет:** ' + version,
      '## Состав текущего пакета', '| Документ | Что решаем | Состояние |', '| --- | --- | --- |',
      ...rows.map((file, i) => '| [Документ](' + file + ') | Содержание | ' +
        (approved[i] ? 'approved ' + approved[i] : 'pending') + ' |'),
      '## История решений пользователя', '| Пакет | Что утверждено | Основание |', '| --- | --- | --- |',
      ...history.map(v => '| ' + v + ' | Выбранные документы | Тестовое решение |'),
      '## Решения по функциям', '| Функция | Ревизия | Что утверждено | Основание |', '| --- | --- | --- | --- |',
      ...local,
      '## Продолжение', 'Проверить состояние задач.',
    ].join('\n'))
  }
  stage('new', 'v0')
  return { write, stage, check: () => validate(root) }
}

test('инициализация, частичное согласие, правки и утверждение второй версии', t => {
  const { stage, check } = fixture(t)
  assert.deepEqual(check(), [])
  stage('draft', 'v1')
  assert.deepEqual(check(), [])
  stage('review', 'v1')
  assert.deepEqual(check(), [])
  stage('review', 'v1', ['v1'], ['v1'])
  assert.deepEqual(check(), [])
  stage('review', 'v2', ['v1'], ['v1'])
  assert.deepEqual(check(), [])
  stage('approved', 'v2', members.map((_, i) => i ? 'v2' : 'v1'), ['v1', 'v2'])
  assert.deepEqual(check(), [])
})

test('утверждение требует истории, завершённых решений и согласованной функции', t => {
  const { stage, check, write } = fixture(t)
  stage('approved', 'v1', members.map(() => 'v1'))
  assert.match(check().join(), /нет решения/)
  stage('approved', 'v1', ['v1'], ['v1'])
  assert.match(check().join(), /нет подтверждения/)
  stage('approved', 'v1', members.map(() => 'v1'), ['v1'])
  write(spec, '**Статус:** draft\n**Ревизия:** v1')
  write(adr, '**Статус:** proposed')
  assert.match(check().join(), /черновик/)
  assert.match(check().join(), /не принято решение/)
})

test('частичное согласие не активирует функцию', t => {
  const { stage, write, check } = fixture(t)
  stage('review', 'v1', members.map(file => file === spec ? 'v1' : null), ['v1'])
  assert.deepEqual(check(), [])
  write(spec, '**Статус:** agreed\n**Ревизия:** v1\n**Основание согласования:** v1')
  assert.match(check().join(), /до утверждения/)
})

test('ошибки формата состояния и ревизии', t => {
  const { write, check } = fixture(t)
  write('PROJECT.md', '**Статус:** review\n**Пакет:** v0')
  write(spec, '- **Статус:** agreed')
  const result = check().join()
  for (const error of [/отсутствует/, /версия пакета/, /ревизия/, /основания согласования/]) {
    assert.match(result, error)
  }
})

test('ссылки относительно документа, регистр, пропуски заголовков и примеры кода', t => {
  const { write, check } = fixture(t)
  write('docs/check.md', '# Тест\n[файл](../README.md#раздел)\n~~~md\n[пример](missing)\n~~~')
  assert.deepEqual(check(), [])
  write('docs/check.md', '# Тест\n### Раздел\n[файл](../readme.md)')
  assert.deepEqual(check(), [
    'docs/check.md:2 пропущен уровень заголовка',
    'docs/check.md:3 неверная ссылка ../readme.md',
  ])
})

test('учебные примеры не требуют согласования, рабочие функции требуют', t => {
  const { write, check } = fixture(t)
  write('examples/' + spec, '# Пример')
  assert.deepEqual(check(), [])
  write(spec, '**Статус:** ready\n**Ревизия:** v1')
  assert.match(check().join(), /статус функции/)
})

test('зависимости исключены, инструкции и документы проекта проверяются', t => {
  const { write, check } = fixture(t)
  const broken = '[missing](missing.md)'
  for (const dir of ['.venv/Lib/site-packages', 'apps/api/.venv/lib', '.local/cache']) {
    write(dir + '/pkg/README.md', broken)
  }
  assert.deepEqual(check(), [])
  write('.agents/roles/example.md', broken)
  write('docs/example.md', broken)
  assert.equal(check().length, 2)
})

test('частичное согласие с новой редакцией не активирует изменённую функцию', t => {
  const { write, stage, check } = fixture(t)
  stage('review', 'v3', ['v1', 'v1', 'v1', 'v1', 'v3'], ['v1', 'v3'])
  write(spec, '**Статус:** agreed\n**Ревизия:** v2\n**Основание согласования:** v3')
  assert.match(check().join(), /до утверждения/)
  stage('review', 'v3', ['v1', 'v1', 'v1', 'v1', 'v1'], ['v1'])
  write(spec, '**Статус:** done\n**Ревизия:** v2\n**Основание согласования:** v1')
  assert.deepEqual(check(), [])
})

test('проект можно продолжить по PROJECT.md без истории чата', t => {
  const { write, check } = fixture(t)
  const state = '# Проект\n**Статус:** draft\n**Пакет:** v1\n## Продолжение\n'
  write('PROJECT.md', state)
  assert.match(check().join(), /Продолжение/)
  write('PROJECT.md', state + 'Уточнить языки распознавания.')
  assert.deepEqual(check(), [])
})

test('завершение сверяется с задачами и ревизией функции, а не с номером пакета', t => {
  const { write, stage, check } = fixture(t)
  stage('approved', 'v6', members.map(() => 'v6'), ['v6'])
  write(spec, '**Статус:** done\n**Ревизия:** v2\n**Основание согласования:** v6')
  const task = (version, status, result) => write('specs/booking/tasks.md', [
    '# Задачи', 'ревизия ' + version,
    '| ID | Шаг | Требование | Задача | Статус | Проверка и результат |',
    '| --- | --- | --- | --- | --- | --- |',
    '| T-1 | 1 | FR-1 | Проверить | ' + status + ' | ' + result + ' |',
  ].join('\n'))
  task('v1', 'in-progress', '')
  assert.match(check().join(), /ревизия/)
  assert.match(check().join(), /незавершённая задача/)
  task('v2', 'done', '')
  assert.match(check().join(), /нет результата/)
  task('v2', 'done', 'Прошёл AC-1')
  assert.deepEqual(check(), [])
  write('specs/booking/plan.md', '# План\nревизия v1')
  assert.match(check().join(), /plan.md.*ревизия/)
})

test('локальные решения независимы от номера пакета и сохраняют порядок', t => {
  const { write, stage, check } = fixture(t)
  const decision = (v, reason = 'Поручение пользователя') =>
    '| [Запись](' + spec + ') | ' + v + ' | Окно записи | ' + reason + ' |'
  function review(local) {
    stage('approved', 'v1', members.map(() => 'v1'), ['v1'], local)
    write(spec, '**Статус:** agreed\n**Ревизия:** v3\n**Основание согласования:** [Решения](../../PROJECT.md#решения-по-функциям)')
    return check()
  }
  assert.deepEqual(review([decision('v2'), decision('v3')]), [])
  assert.match(review([decision('v2', '')]).join(), /неполное решение/)
  assert.match(review([decision('v3'), decision('v3')]).join(), /повтор/)
  assert.match(review([decision('v4')]).join(), /опережает/)
})
