'use strict';

const FolioControls = (() => {
  function popover(trigger, panel) {
    const root = trigger.closest('.picker');
    const close = (restoreFocus = false) => {
      panel.hidden = true;
      trigger.setAttribute('aria-expanded', 'false');
      if (restoreFocus) trigger.focus();
    };
    root.addEventListener('focusout', event => {
      if (event.relatedTarget && !root.contains(event.relatedTarget)) close();
    });
    root.addEventListener('keydown', event => {
      if (panel.hidden || event.key !== 'Escape') return;
      event.preventDefault();
      event.stopPropagation();
      close(true);
    });
    document.addEventListener('pointerdown', event => {
      if (!root.contains(event.target)) close();
    });
    return {
      close,
      open() {
        panel.hidden = false;
        trigger.setAttribute('aria-expanded', 'true');
      },
    };
  }

  function picker(trigger, panel, onSelect) {
    const popup = popover(trigger, panel);
    let options = [];
    let selected = null;
    const buttons = () => [...panel.querySelectorAll('button')];
    const open = (last = false) => {
      const items = buttons();
      if (!items.length) return;
      popup.open();
      const current = items.find(item => item.getAttribute('aria-selected') === 'true');
      (current || (last ? items.at(-1) : items[0])).focus();
    };
    trigger.addEventListener('click', () => {
      if (panel.hidden) open();
      else popup.close(true);
    });
    trigger.addEventListener('keydown', event => {
      if (!['ArrowDown', 'ArrowUp'].includes(event.key)) return;
      event.preventDefault();
      open(event.key === 'ArrowUp');
    });
    panel.addEventListener('keydown', event => {
      const items = buttons();
      const index = items.indexOf(event.target);
      const next = { ArrowDown: Math.min(index + 1, items.length - 1), ArrowUp: Math.max(index - 1, 0), Home: 0, End: items.length - 1 };
      if (!(event.key in next)) return;
      event.preventDefault();
      items[next[event.key]]?.focus();
    });
    return {
      close: popup.close,
      set(items, value) {
        if (selected === value && JSON.stringify(options) === JSON.stringify(items)) return;
        options = items;
        selected = value;
        popup.close(panel.contains(document.activeElement));
        panel.replaceChildren(...items.map(item => {
          const option = document.createElement('button');
          option.type = 'button';
          option.className = 'picker-option';
          option.tabIndex = -1;
          option.setAttribute('role', 'option');
          option.setAttribute('aria-selected', String(item.value === value));
          option.textContent = item.label;
          if (item.detail) {
            const detail = document.createElement('small');
            detail.textContent = item.detail;
            option.append(detail);
          }
          option.addEventListener('click', () => {
            popup.close(true);
            onSelect(item.value);
          });
          return option;
        }));
      },
    };
  }

  const shortDate = new Intl.DateTimeFormat('en', { dateStyle: 'full', timeZone: 'UTC' });
  const monthLabel = new Intl.DateTimeFormat('en', { month: 'long', year: 'numeric', timeZone: 'UTC' });
  const workDate = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Manila', year: 'numeric', month: '2-digit', day: '2-digit' });
  const dateKey = date => date.toISOString().slice(0, 10);

  function parseDate(value) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith('0000')) return null;
    const date = new Date(`${value}T00:00:00Z`);
    return !Number.isNaN(date.getTime()) && dateKey(date) === value ? date : null;
  }

  function calendar({ trigger, panel, field, grid, heading, previous, next }) {
    const popup = popover(trigger, panel);
    let active;
    function render(focusDay = false) {
      const first = new Date(active);
      first.setUTCDate(1);
      heading.textContent = monthLabel.format(first);
      grid.replaceChildren();
      for (const name of ['Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su']) {
        const day = document.createElement('span');
        day.textContent = name;
        day.setAttribute('aria-hidden', 'true');
        grid.append(day);
      }
      for (let i = 0; i < (first.getUTCDay() + 6) % 7; i++) grid.append(document.createElement('span'));
      const cursor = new Date(first);
      while (cursor.getUTCMonth() === first.getUTCMonth()) {
        const key = dateKey(cursor);
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'calendar-day';
        button.textContent = cursor.getUTCDate();
        button.tabIndex = key === dateKey(active) ? 0 : -1;
        button.setAttribute('aria-label', shortDate.format(cursor));
        button.setAttribute('aria-pressed', String(key === field.value));
        button.addEventListener('click', () => {
          field.value = key;
          field.removeAttribute('aria-invalid');
          popup.close(true);
        });
        grid.append(button);
        cursor.setUTCDate(cursor.getUTCDate() + 1);
      }
      if (focusDay) grid.querySelector('[tabindex="0"]')?.focus();
    }
    trigger.addEventListener('click', () => {
      if (!panel.hidden) return popup.close(true);
      active = parseDate(field.value) || parseDate(workDate.format());
      popup.open();
      render(true);
    });
    function changeMonth(step) {
      const month = new Date(active);
      month.setUTCMonth(month.getUTCMonth() + step, 1);
      if (!parseDate(dateKey(month))) return;
      active = month;
      render();
    }
    previous.addEventListener('click', () => changeMonth(-1));
    next.addEventListener('click', () => changeMonth(1));
    grid.addEventListener('keydown', event => {
      const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[event.key];
      if (!step) return;
      event.preventDefault();
      const day = new Date(active);
      day.setUTCDate(day.getUTCDate() + step);
      if (!parseDate(dateKey(day))) return;
      active = day;
      render(true);
    });
    return popup;
  }

  function progress(track, complete, total) {
    const maximum = total || 1;
    track.setAttribute('aria-valuenow', complete);
    track.setAttribute('aria-valuemax', maximum);
    track.firstElementChild.style.width = `${complete / maximum * 100}%`;
  }

  return { picker, calendar, progress, parseDate, today: () => workDate.format() };
})();
