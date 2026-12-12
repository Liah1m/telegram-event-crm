document.querySelectorAll('[data-switch]').forEach(input => {
  input.addEventListener('change', () => input.form.requestSubmit())
})

for (const form of document.querySelectorAll('.questionnaire')) {
  const box = form.querySelector('.questions')
  form.querySelector('.add-question').addEventListener('click', () => {
    const node = document.querySelector('#custom-row').content.firstElementChild.cloneNode(true)
    box.append(node)
    node.querySelector('input').focus()
  })
  form.addEventListener('submit', () => {
    const fields = []
    for (const select of form.querySelectorAll('[data-contact]')) {
      if (select.value !== 'off') fields.push({
        key: select.dataset.contact, required: select.value === 'required'
      })
    }
    for (const row of box.children) {
      fields.push({key: row.dataset.key, label: row.querySelector('input').value,
        required: row.querySelector('[type=checkbox]').checked})
    }
    form.elements.fields.value = JSON.stringify(fields)
  })
}

document.addEventListener('click', event => {
  if (event.target.matches('.remove')) event.target.parentElement.remove()
})

function timeList(container, slots, automatic = false) {
  const rows = document.createElement('div')
  const add = document.createElement('button')
  add.type = 'button'
  add.className = 'light add-time'
  add.textContent = '＋ Добавить время'
  container.append(rows, add)
  function append(slot) {
    const row = document.querySelector('#time-row').content.firstElementChild.cloneNode(true)
    const time = row.querySelector('[type=time]')
    const capacity = row.querySelector('[type=number]')
    const open = row.querySelector('[type=checkbox]')
    if (automatic) open.parentElement.hidden = true
    if (slot) {
      time.value = slot.time
      capacity.value = slot.capacity
      open.checked = slot.open
      if (slot.used) {
        time.readOnly = true
        capacity.min = slot.used
        row.querySelector('.remove').remove()
        capacity.title = 'Уже записано: ' + slot.used
      }
    } else {
      capacity.value = 1
    }
    rows.append(row)
    if (!slot) time.focus()
  }
  slots.forEach(append)
  add.addEventListener('click', () => append())
  return append
}

function slotValues(element) {
  return [...element.querySelectorAll('.time-row')].map(row => ({
    time: row.querySelector('[type=time]').value,
    capacity: Number(row.querySelector('[type=number]').value),
    open: row.querySelector('[type=checkbox]').checked
  }))
}

const manual = document.querySelector('#manual')
if (manual) {
  const week = document.querySelector('[data-grid]')
  const grid = JSON.parse(week.dataset.grid)
  const format = new Intl.DateTimeFormat('ru', {
    day:'numeric', month:'long', weekday:'long', timeZone:'Europe/Moscow'
  })
  const container = document.getElementById('day-rows')
  for (const button of week.closest('.planner').querySelectorAll('[data-edit]')) {
    button.addEventListener('click', () => {
      container.replaceChildren()
      const edit = button.dataset.edit
      for (const [date, slots] of Object.entries(grid).sort()) {
        if (date < week.dataset.today || (edit !== 'week' && edit !== date)) continue
        const section = document.createElement('section')
        section.dataset.date = date
        const header = document.createElement('h3')
        header.textContent = format.format(new Date(date + 'T12:00:00+03:00'))
        section.append(header)
        container.append(section)
        const active = slots.filter(slot => !slot.past)
        const add = timeList(section, active)
        if (!active.length && edit !== 'week') add()
      }
      document.querySelector('#edit-days').showModal()
    })
  }
  manual.addEventListener('submit', () => {
    manual.elements.days.value = JSON.stringify([...container.children].map(section => ({
      date: section.dataset.date, slots: slotValues(section)
    })))
  })

  const automatic = document.querySelector('#automatic')
  const add = timeList(document.querySelector('#fill-rows'), [], true)
  add()
  automatic.addEventListener('submit', event => {
    const slots = slotValues(automatic)
    if (!slots.length) {
      event.preventDefault()
      add()
      automatic.reportValidity()
      return
    }
    automatic.elements.slots.value = JSON.stringify(slots)
  })
}
