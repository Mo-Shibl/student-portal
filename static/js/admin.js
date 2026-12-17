(function () {
  const { $, $$, on, toast, valid, readState, writeState } = window.Portal;

  // Admin requests
  function selectRequest(row) {
    $$('#requests-table tbody tr').forEach(r => r.classList.toggle('is-selected', r === row));
    $('#selected-title').textContent = row.cells[2].textContent;
    const dates = { 1: 'September 14, 2025' };
    const dateLabel = dates[row.dataset.requestId] || 'Today';
    $('.selected-request__meta').textContent = `${row.cells[0].textContent} · Submitted ${dateLabel}`;
  }
  function bindRequestRow(row) {
    on(row, 'click', () => selectRequest(row));
    on(row, 'keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); selectRequest(row); } });
  }
  $$('#requests-table tbody tr').forEach(bindRequestRow);
  const requestsTable = $('#requests-table tbody');
  const savedRequests = readState('requests') || [];
  if (requestsTable) savedRequests.forEach(request => {
    const row = document.createElement('tr');
    row.className = 'table__row';
    row.dataset.requestId = request.id;
    row.tabIndex = 0;
    const student = document.createElement('th');
    student.scope = 'row';
    student.className = 'table__cell table__cell--strong';
    student.textContent = request.studentName;
    const type = document.createElement('td');
    type.className = 'table__cell';
    type.textContent = request.type;
    const subject = document.createElement('td');
    subject.className = 'table__cell';
    subject.textContent = request.subject;
    const status = document.createElement('td');
    status.className = 'table__cell';
    const badge = document.createElement('span');
    badge.className = `badge badge--${request.status.toLowerCase()}`;
    badge.textContent = request.status;
    status.append(badge);
    row.append(student, type, subject, status);
    requestsTable.append(row);
    bindRequestRow(row);
  });
  [['#approve-btn', 'Approved'], ['#reject-btn', 'Rejected']].forEach(([id, status]) => on($(id), 'click', () => {
    const badge = $('#requests-table .is-selected .badge');
    if (!badge) return;
    badge.textContent = status;
    badge.className = `badge badge--${status.toLowerCase()}`;
    const selectedRow = $('#requests-table .is-selected');
    const savedRequests = readState('requests') || [];
    const request = savedRequests.find(item => item.id === selectedRow.dataset.requestId);
    if (request) {
      request.status = status;
      writeState('requests', savedRequests);
    }
    toast(`Request ${status.toLowerCase()}.`);
  }));

  // Admin announcements (syncs to Student Announcements)
  const editor = $('#announcement-editor');
  let currentAnnouncement = null;
  function syncAnnouncementsToStudent() {
    const announcements = $$('#admin-announcement-list > li').map(item => ({
      datetime: $('.date-box', item).getAttribute('datetime') || '',
      day: $('.date-box__day', item).textContent,
      month: $('.date-box__month', item).textContent,
      title: $('.announcement__title', item).textContent,
      text: $('.announcement__text', item).textContent,
      date: $('.announcement__date', item).textContent
    }));
    writeState('announcements', announcements);
    const studentList = $('#student-announcement-list');
    if (!studentList) return;
    studentList.innerHTML = '';
    $$('#admin-announcement-list > li').forEach((item, idx) => {
      const clone = document.createElement('li');
      clone.className = 'announcement';
      const day = $('.date-box__day', item).textContent;
      const month = $('.date-box__month', item).textContent;
      const dt = $('.date-box', item).getAttribute('datetime') || '';
      const title = $('.announcement__title', item).textContent;
      const text = $('.announcement__text', item).textContent;
      const date = $('.announcement__date', item).textContent;
      const badge = idx === 0 ? '<span class="badge badge--new">New</span>' : '<span class="badge badge--category">University</span>';
      clone.innerHTML = `<time class="date-box" datetime="${dt}"><span class="date-box__day">${day}</span><span class="date-box__month">${month}</span></time><article class="announcement__body">${badge}<h2 class="announcement__title">${title}</h2><p class="announcement__text">${text}</p><p class="announcement__date">${date}</p></article>`;
      studentList.append(clone);
    });
  }
  const savedAnnouncements = readState('announcements');
  const adminAnnouncementList = $('#admin-announcement-list');
  if (savedAnnouncements && adminAnnouncementList) {
    const template = adminAnnouncementList.firstElementChild.cloneNode(true);
    adminAnnouncementList.replaceChildren();
    savedAnnouncements.forEach((announcement, index) => {
      const item = template.cloneNode(true);
      item.dataset.announcementId = String(index + 1);
      $('.date-box', item).dateTime = announcement.datetime;
      $('.date-box__day', item).textContent = announcement.day;
      $('.date-box__month', item).textContent = announcement.month;
      $('.announcement__title', item).textContent = announcement.title;
      $('.announcement__text', item).textContent = announcement.text;
      $('.announcement__date', item).textContent = announcement.date;
      adminAnnouncementList.append(item);
    });
  }
  function openEditor(item) {
    currentAnnouncement = item;
    $('#announcement-editor-title').textContent = item ? 'Edit Announcement' : 'Add Announcement';
    $('#announcement-editor-badge').textContent = item ? 'E' : '+';
    $('#announcement-title').value = item ? $('.announcement__title', item).textContent : '';
    $('#announcement-content').value = item ? $('.announcement__text', item).textContent : '';
    editor.hidden = false;
    $('#announcement-title').focus();
  }
  on($('#add-announcement-btn'), 'click', () => openEditor(null));
  on($('#announcement-cancel'), 'click', () => editor.hidden = true);
  on($('#admin-announcement-list'), 'click', e => {
    const button = e.target.closest('.btn-edit-announcement');
    if (button) openEditor(button.closest('li'));
  });
  on($('#announcement-form'), 'submit', e => {
    e.preventDefault();
    if (!valid(e.target)) return;
    const list = $('#admin-announcement-list');
    if (!currentAnnouncement) {
      const now = new Date();
      currentAnnouncement = list.firstElementChild.cloneNode(true);
      $('.date-box__day', currentAnnouncement).textContent = now.getDate();
      $('.date-box__month', currentAnnouncement).textContent = now.toLocaleString('en', { month: 'short' }).toUpperCase();
      $('.date-box', currentAnnouncement).dateTime = now.toLocaleDateString('en-CA');
      $('.announcement__date', currentAnnouncement).textContent = now.toLocaleDateString('en-US', { dateStyle: 'long' });
      list.prepend(currentAnnouncement);
    }
    $('.announcement__title', currentAnnouncement).textContent = $('#announcement-title').value.trim();
    $('.announcement__text', currentAnnouncement).textContent = $('#announcement-content').value.trim();
    editor.hidden = true;
    syncAnnouncementsToStudent();
    toast('Announcement saved.');
  });

  // Admin courses (syncs with Student Browse & Register)
  const savedCourses = readState('courses') || {};
  $$('#edit-select, #delete-select').forEach(select => {
    Object.entries(savedCourses).forEach(([code, course]) => {
      const option = [...select.options].find(item => item.value === code);
      if (course.deleted) {
        option?.remove();
      } else if (option) {
        option.textContent = `${code} – ${course.name}`;
      } else {
        select.add(new Option(`${code} – ${course.name}`, code));
      }
    });
  });
  $$('#add-course-form, #edit-course-form, #delete-course-form').forEach(form => on(form, 'submit', e => {
    e.preventDefault();
    if (!valid(form)) return;
    const selects = $$('#edit-select, #delete-select');
    if (form.id === 'add-course-form') {
      const code = $('#add-code').value.trim().toUpperCase();
      const name = $('#add-name').value.trim();
      const credits = $('#add-credits').value.trim();
      const capacity = $('#add-capacity').value.trim();
      const courseUpdates = readState('courses') || {};
      courseUpdates[code] = { name, credits, capacity, deleted: false };
      writeState('courses', courseUpdates);
      selects.forEach(s => {
        if (![...s.options].some(option => option.value === code)) {
          s.add(new Option(`${code} – ${name}`, code));
        }
      });
      const tr = document.createElement('tr');
      tr.className = 'table__row';
      tr.dataset.course = code;
      tr.innerHTML = `<th scope="row" class="table__cell table__cell--strong">${code}</th><td class="table__cell">${name}</td><td class="table__cell">${credits}</td><td class="table__cell seats seats--seats">${capacity} seats</td>`;
      const courseTable = $('#course-table tbody');
      const registerList = $('#register-form .list');
      if (courseTable) courseTable.append(tr);
      if (registerList) registerList.append(makeCourseRadioRow('register_course', code, name, credits));
      toast(`${code} added.`);
    } else {
      const code = $('select', form).value;
      if (form.id === 'delete-course-form') {
        if (!e.submitter.dataset.sure) { e.submitter.dataset.sure = 1; e.submitter.textContent = `Confirm delete ${code}`; return; }
        const courseUpdates = readState('courses') || {};
        courseUpdates[code] = { ...(courseUpdates[code] || {}), deleted: true };
        writeState('courses', courseUpdates);
        selects.forEach(s => $(`option[value="${CSS.escape(code)}"]`, s)?.remove());
        $(`#course-table tbody tr[data-course="${CSS.escape(code)}"]`)?.remove();
        $(`#register-form input[value="${CSS.escape(code)}"]`)?.closest('li')?.remove();
        toast(`${code} deleted.`);
      } else {
        const newName = $('#edit-name').value.trim();
        const newCredits = $('#edit-credits').value.trim();
        const courseUpdates = readState('courses') || {};
        courseUpdates[code] = {
          ...(courseUpdates[code] || {}),
          name: newName,
          credits: newCredits,
          deleted: false
        };
        writeState('courses', courseUpdates);
        selects.forEach(select => {
          const option = [...select.options].find(item => item.value === code);
          if (option) option.textContent = `${code} – ${newName}`;
        });
        const row = $(`#course-table tbody tr[data-course="${CSS.escape(code)}"]`);
        if (row) { row.cells[1].textContent = newName; row.cells[2].textContent = newCredits; }
        toast(`Changes to ${code} saved.`);
      }
    }
    form.reset();
  }));
  const deleteForm = $('#delete-course-form');
  const resetDelete = () => { const b = $('[type=submit]', deleteForm); delete b.dataset.sure; b.textContent = 'Delete course'; };
  on(deleteForm, 'reset', resetDelete);
  on(deleteForm, 'change', resetDelete);
  on($('#edit-select'), 'change', e => {
    const [code, name] = e.target.selectedOptions[0].text.split(' – ');
    $('#edit-code').value = code;
    $('#edit-name').value = name;
    $('#edit-credits').value = { CS101: 3, MATH204: 3, ENG112: 2, CS220: 4 }[code] || '3';
  });

  // Grades and attendance wizards (scoped per wizard instance + syncs to Student Grades)
  $$('.wizard').forEach(wizard => {
    let step = 1;
    const show = n => {
      step = n;
      $$('.wizard__step', wizard).forEach(s => { s.hidden = +s.dataset.step !== n; s.classList.toggle('is-active', !s.hidden); });
      $$('.step', wizard).forEach(s => {
        const i = +s.dataset.step;
        s.classList.toggle('is-active', i === n);
        s.classList.toggle('is-done', i < n);
        i === n ? s.setAttribute('aria-current', 'step') : s.removeAttribute('aria-current');
      });
    };
    const picked = name => $(`input[name=${name}]:checked`, wizard);
    const summary = () => {
      const student = picked('student'), course = picked('course');
      if (!student) return;
      const name = $('.list-row__title', student.parentElement).textContent;
      $('.selected-student-text', wizard).textContent = `${name} · ${student.value}`;
      if (course) $('.selected-summary-text', wizard).textContent = `${name} · ${course.value}` + (wizard.id === 'attendance-form' ? ' · September 15, 2025' : '');
    };
    $$('.list-row__input', wizard).forEach(input => on(input, 'click', () => { summary(); show(step + 1); }));
    $$('.step', wizard).forEach(s => on(s, 'click', () => { if (+s.dataset.step < step) show(+s.dataset.step); }));
    on($('#grade-select', wizard), 'change', e => {
      const points = { A: 4, 'A-': 3.7, 'B+': 3.3, B: 3, 'B-': 2.7, 'C+': 2.3, C: 2, D: 1, F: 0 }[e.target.value];
      const result = $('#updated-result', wizard);
      result.textContent = points ? 'Pass' : 'Fail';
      result.className = `result-box__value result-box__value--${points ? 'pass' : 'fail'}`;
      $('#updated-gpa', wizard).textContent = (3.74 + (points - 3.7) * 3 / 42).toFixed(2);
    });
    on(wizard, 'submit', e => {
      e.preventDefault();
      $('.form__success', wizard).hidden = false;
      if (wizard.id === 'grades-form') {
        const student = picked('student'), course = picked('course');
        const grade = $('#grade-select', wizard).value;
        const isPass = grade !== 'F';
        if (student?.value === '202410284' && course) {
          const gradeUpdates = readState('grades') || {};
          const newGpa = $('#updated-gpa', wizard).textContent;
          gradeUpdates[`${student.value}:${course.value}`] = grade;
          gradeUpdates[`${student.value}:gpa`] = newGpa;
          writeState('grades', gradeUpdates);
          $$('#current-grades-table tbody tr').forEach(r => {
            if (r.cells[0].textContent === course.value) {
              r.cells[2].textContent = grade;
              r.cells[3].innerHTML = `<span class="badge badge--${isPass ? 'pass' : 'rejected'}">${isPass ? 'Pass' : 'Fail'}</span>`;
            }
          });
          const studentGpa = $('.gpa');
          const studentStat = $('#view-student-grades .stat__value');
          if (studentGpa) studentGpa.textContent = newGpa;
          if (studentStat) studentStat.textContent = newGpa;
        }
        toast('Grade updated.');
      } else {
        const status = picked('status')?.value || 'present';
        toast(`Attendance marked as ${status}.`);
      }
    });
    on(wizard, 'change', () => $('.form__success', wizard).hidden = true);
    $$('#grades-cancel, #attendance-cancel', wizard).forEach(b => on(b, 'click', () => { wizard.reset(); $('.form__success', wizard).hidden = true; show(1); }));
  });
})();
