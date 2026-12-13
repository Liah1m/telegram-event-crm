document.querySelectorAll('[data-switch]').forEach(input => {
  input.addEventListener('change', () => input.form.requestSubmit())
})

document.querySelectorAll('[data-open]').forEach(button => {
  button.addEventListener('click', () => document.getElementById(button.dataset.open).showModal())
})
document.querySelectorAll('[data-close]').forEach(button => {
  button.addEventListener('click', () => button.closest('dialog').close())
})
document.querySelector('#search')?.addEventListener('input', event => {
  const query = event.target.value.trim().toLowerCase()
  const rows = [...document.querySelectorAll('[data-login]')]
  rows.forEach(row => { row.hidden = !row.dataset.login.includes(query) })
  document.querySelector('#no-results').hidden = rows.some(row => !row.hidden)
})

const filter = document.querySelector('[data-filter]')
const statusFilter = document.querySelector('[data-status]')
function filterRows() {
  const term = filter.value.trim().toLowerCase()
  let found = false
  for (const row of document.querySelectorAll('[data-item]')) {
    const content = [...row.children].filter(el => !el.matches('dialog,button'))
      .map(el => el.textContent).join(' ').toLowerCase()
    const matches = content.includes(term) || (/^[+()\d -]+$/.test(term) &&
      term.match(/\d/) && content.replace(/\D/g,'').includes(term.replace(/\D/g,'')))
    row.hidden = !matches || (statusFilter?.value && row.dataset.state !== statusFilter.value)
    if (!row.hidden) found = true
  }
  document.querySelector('#no-results').hidden = found
}
filter?.addEventListener('input', filterRows)
statusFilter?.addEventListener('change', filterRows)
const times = document.querySelector('[data-terms]')
times?.addEventListener('change', () => {
  document.querySelector('#terms').textContent = times.selectedOptions[0].dataset.note
})
