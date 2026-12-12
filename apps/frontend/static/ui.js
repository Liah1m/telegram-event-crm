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
