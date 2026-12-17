window.Portal = (function () {
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const on = (element, type, handler) => element && element.addEventListener(type, handler);

  function toast(message) {
    $('.toast')?.remove();
    const notice = Object.assign(document.createElement('p'), {
      className: 'toast',
      textContent: message
    });
    notice.setAttribute('role', 'status');
    document.body.append(notice);
    setTimeout(() => notice.remove(), 3500);
  }

  function valid(form) {
    const invalidFields = $$('input, select, textarea', form).filter(field =>
      !field.checkValidity() || (field.required && !field.value.trim())
    );
    $$('[aria-invalid]', form).forEach(field => field.removeAttribute('aria-invalid'));
    invalidFields.forEach(field => field.setAttribute('aria-invalid', 'true'));
    if (invalidFields.length) {
      invalidFields[0].focus();
      toast('Please complete the highlighted fields.');
    }
    return invalidFields.length === 0;
  }

  function readState(key) {
    const savedState = localStorage.getItem(`northbridge-portal:${key}`);
    return savedState === null ? null : JSON.parse(savedState);
  }

  function writeState(key, value) {
    localStorage.setItem(`northbridge-portal:${key}`, JSON.stringify(value));
  }

  return { $, $$, on, toast, valid, readState, writeState };
})();

(function () {
  const { $, $$, on, readState, writeState } = window.Portal;

  if (document.body.classList.contains('portal')) {
    const helpButton = Object.assign(document.createElement('button'), {
      type: 'button',
      className: 'help-button',
      id: 'help-button',
      textContent: '?'
    });
    helpButton.setAttribute('aria-label', 'Help');
    document.body.append(helpButton);
    on(helpButton, 'click', () => window.Portal.toast('Need help? Contact Student Affairs.'));
  }

  const app = $('.app');
  const sidebarToggle = $('.sidebar-toggle');
  if (app && sidebarToggle) {
    const sidebarKey = document.body.classList.contains('portal--admin')
      ? 'administrator-sidebar-collapsed'
      : 'student-sidebar-collapsed';
    const setCollapsed = collapsed => {
      app.classList.toggle('app--sidebar-collapsed', collapsed);
      sidebarToggle.setAttribute('aria-expanded', String(!collapsed));
      sidebarToggle.setAttribute(
        'aria-label',
        collapsed ? 'Expand sidebar' : 'Collapse sidebar'
      );
    };
    setCollapsed(readState(sidebarKey) === true);
    on(sidebarToggle, 'click', () => {
      const collapsed = !app.classList.contains('app--sidebar-collapsed');
      setCollapsed(collapsed);
      writeState(sidebarKey, collapsed);
    });
  }

  // Scoped Tabs (Register/Drop & Admin Courses)
  $$('.tabs').forEach(tabGroup => {
    const scope = tabGroup.closest('.view-section');
    $$('.tab', tabGroup).forEach(tab => on(tab, 'click', () => $$('.tab', tabGroup).forEach(t => {
      const active = t === tab;
      t.classList.toggle('is-active', active);
      t.setAttribute('aria-selected', active);
      $('#panel-' + t.dataset.tab, scope).hidden = !active;
    })));
  });
})();
