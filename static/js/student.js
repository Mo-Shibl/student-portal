(function () {
  const { $, $$, on, toast, valid, readState, writeState } = window.Portal;

  const savedProfile = readState('profile');
  if (savedProfile) {
    const userName = $('#student-user-card .user-card__name');
    const profileName = $('#profile-name');
    const profileHeading = $('.profile__name');
    const profilePhone = $('#profile-phone');
    const welcomeTitle = $('#welcome-title');
    if (userName) userName.textContent = savedProfile.name;
    if (profileName) profileName.textContent = savedProfile.name;
    if (profileHeading) profileHeading.textContent = savedProfile.name;
    if (profilePhone) profilePhone.textContent = savedProfile.phone;
    if (welcomeTitle) welcomeTitle.textContent = `Welcome back, ${savedProfile.name.split(/\s+/)[0]}.`;
  }

  const savedGrades = readState('grades') || {};
  const gradesTable = $('#current-grades-table');
  if (gradesTable) {
    Object.entries(savedGrades).forEach(([key, grade]) => {
      if (key.endsWith(':gpa')) return;
      const courseCode = key.split(':')[1];
      [...gradesTable.tBodies[0].rows].forEach(row => {
        if (row.cells[0].textContent !== courseCode) return;
        row.cells[2].textContent = grade;
        const passed = grade !== 'F';
        row.cells[3].innerHTML = `<span class="badge badge--${passed ? 'pass' : 'rejected'}">${passed ? 'Pass' : 'Fail'}</span>`;
      });
      const transcript = $('#transcript-table');
      if (transcript) {
        [...transcript.tBodies[0].rows].forEach(row => {
          if (row.cells[1].textContent !== courseCode) return;
          row.cells[3].textContent = grade;
          row.cells[4].innerHTML = `<span class="badge badge--${grade === 'F' ? 'rejected' : 'pass'}">${grade === 'F' ? 'Fail' : 'Pass'}</span>`;
        });
      }
    });
    const savedGpa = savedGrades['202410284:gpa'];
    if (savedGpa) {
      const gpa = $('.gpa');
      const stat = $('#view-student-grades .stat__value');
      if (gpa) gpa.textContent = savedGpa;
      if (stat) stat.textContent = savedGpa;
    }
  }

  const studentAnnouncements = $('#student-announcement-list');
  const savedAnnouncements = readState('announcements');
  if (studentAnnouncements && savedAnnouncements) {
    studentAnnouncements.replaceChildren();
    savedAnnouncements.forEach((announcement, index) => {
      const item = document.createElement('li');
      item.className = 'announcement';
      const dateBox = document.createElement('time');
      dateBox.className = 'date-box';
      dateBox.dateTime = announcement.datetime;
      const day = document.createElement('span');
      day.className = 'date-box__day';
      day.textContent = announcement.day;
      const month = document.createElement('span');
      month.className = 'date-box__month';
      month.textContent = announcement.month;
      dateBox.append(day, month);

      const body = document.createElement('article');
      body.className = 'announcement__body';
      const badge = document.createElement('span');
      badge.className = `badge ${index === 0 ? 'badge--new' : 'badge--category'}`;
      badge.textContent = index === 0 ? 'New' : 'University';
      const title = document.createElement('h2');
      title.className = 'announcement__title';
      title.textContent = announcement.title;
      const text = document.createElement('p');
      text.className = 'announcement__text';
      text.textContent = announcement.text;
      const date = document.createElement('p');
      date.className = 'announcement__date';
      date.textContent = announcement.date;
      body.append(badge, title, text, date);
      item.append(dateBox, body);
      studentAnnouncements.append(item);
    });
  }

  // Profile (syncs name to sidebar & home welcome)
  const profileDialog = $('#edit-profile-dialog');
  on($('#edit-profile-btn'), 'click', () => profileDialog.showModal());
  on($('#edit-profile-cancel'), 'click', () => profileDialog.close());
  on($('#edit-profile-form'), 'submit', () => {
    const name = $('#edit-name').value.trim();
    if (!name) return;
    const phone = $('#edit-phone').value.trim();
    writeState('profile', { name, phone });
    $('#profile-name').textContent = $('.profile__name').textContent = name;
    $('#profile-phone').textContent = phone;
    const userName = $('#student-user-card .user-card__name');
    const welcomeTitle = $('#welcome-title');
    if (userName) userName.textContent = name;
    if (welcomeTitle) welcomeTitle.textContent = `Welcome back, ${name.split(/\s+/)[0]}.`;
    toast('Profile updated.');
  });

  // Helper: build radio list row for Register/Drop
  function makeCourseRadioRow(name, code, title, credits) {
    const li = document.createElement('li');
    li.className = 'list-row';
    li.innerHTML = `<label class="list-row__label"><input class="list-row__input" type="radio" name="${name}" value="${code}" required><span class="list-row__text"><strong class="list-row__title">${code}</strong><span class="list-row__meta">${title} &middot; ${credits} credit hours</span></span></label>`;
    return li;
  }

  const courseChanges = readState('courses') || {};
  const registerList = $('#register-form .list');
  if (registerList) {
    Object.entries(courseChanges).forEach(([code, course]) => {
      const input = $(`#register-form input[value="${CSS.escape(code)}"]`);
      if (course.deleted) {
        input?.closest('li')?.remove();
      } else if (input) {
        const title = $('.list-row__title', input.closest('li'));
        const meta = $('.list-row__meta', input.closest('li'));
        if (title) title.textContent = code;
        if (meta && course.name) meta.textContent = `${course.name} · ${course.credits} credit hours`;
      } else {
        registerList.append(makeCourseRadioRow('register_course', code, course.name, course.credits));
      }
    });
  }

  const enrollmentChanges = readState('enrollmentChanges') || {};
  const dropList = $('#drop-form .list');
  if (dropList) {
    Object.entries(enrollmentChanges).forEach(([code, isRegistered]) => {
      const input = $(`#drop-form input[value="${CSS.escape(code)}"]`);
      if (!isRegistered) {
        input?.closest('li')?.remove();
      } else if (!input) {
        const course = courseChanges[code] || {};
        dropList.append(makeCourseRadioRow('drop_course', code, course.name || code, course.credits || '3'));
      }
    });
  }

  const scheduleBody = $('#schedule-table tbody');
  if (scheduleBody) {
    Object.entries(enrollmentChanges).forEach(([code, isRegistered]) => {
      const rows = [...scheduleBody.rows].filter(item => item.cells[0].textContent === code);
      if (!isRegistered) {
        rows.forEach(row => row.remove());
      } else if (!rows.length) {
        const newRow = document.createElement('tr');
        newRow.className = 'table__row';
        newRow.innerHTML = `<th scope="row" class="table__cell table__cell--strong">${code}</th><td class="table__cell">Friday</td><td class="table__cell">10:00 – 11:30</td><td class="table__cell">Science 105</td><td class="table__cell">Dr. Alex Morgan</td>`;
        scheduleBody.append(newRow);
      }
    });
  }

  // Register / drop (updates Drop list, Schedule table, and Course seats)
  const confirmDialog = $('#confirmation-dialog');
  let pending;
  ['register', 'drop'].forEach(action => {
    const form = $(`#${action}-form`);
    on(form, 'change', () => $(`#${action}-continue`).disabled = false);
    on(form, 'submit', e => {
      e.preventDefault();
      const course = new FormData(form).get(`${action}_course`);
      if (!course) return;
      pending = { action, course, form };
      $('#confirmation-title').textContent = `${action === 'drop' ? 'Drop' : 'Register'} this course?`;
      $('#confirmation-course').textContent = course;
      $('#confirmation-icon').className = `modal__icon icon icon-${action === 'drop' ? 'trash' : 'plus'}`;
      confirmDialog.showModal();
    });
  });
  on($('#confirm-cancel'), 'click', () => confirmDialog.close());
  on($('#confirm-btn'), 'click', () => {
    if (!pending) return;
    confirmDialog.close();
    const { action, course, form } = pending;
    const updatedEnrollments = readState('enrollmentChanges') || {};
    updatedEnrollments[course] = action === 'register';
    writeState('enrollmentChanges', updatedEnrollments);
    const courseRow = $(`#course-table tbody tr[data-course="${CSS.escape(course)}"]`);
    const courseTitle = courseRow ? courseRow.cells[1].textContent : courseChanges[course]?.name || course;
    const courseCredits = courseRow ? courseRow.cells[2].textContent : courseChanges[course]?.credits || '3';

    if (action === 'register') {
      const dropList = $('#drop-form .list');
      if (dropList && !$(`#drop-form input[value="${CSS.escape(course)}"]`)) {
        dropList.append(makeCourseRadioRow('drop_course', course, courseTitle, courseCredits));
      }
      const schedBody = $('#schedule-table tbody');
      if (schedBody && !$$('#schedule-table tbody tr').some(r => r.cells[0].textContent === course)) {
        const tr = document.createElement('tr');
        tr.className = 'table__row';
        tr.innerHTML = `<th scope="row" class="table__cell table__cell--strong">${course}</th><td class="table__cell">Friday</td><td class="table__cell">10:00 &ndash; 11:30</td><td class="table__cell">Science 105</td><td class="table__cell">Dr. Alex Morgan</td>`;
        schedBody.append(tr);
      }
    } else {
      $(`#drop-form input[value="${CSS.escape(course)}"]`)?.closest('li')?.remove();
      $$('#schedule-table tbody tr').forEach(r => { if (r.cells[0].textContent === course) r.remove(); });
    }

    toast(`${course} ${action === 'drop' ? 'dropped' : 'registered'}.`);
    form.reset();
    $(`#${action}-continue`).disabled = true;
  });

  // Student request (adds new Pending row to Admin Requests)
  const requestForm = $('#request-form');
  on(requestForm, 'submit', e => {
    e.preventDefault();
    if (!valid(requestForm)) return;
    const requests = readState('requests') || [];
    requests.unshift({
      id: String(Date.now()),
      studentName: $('#student-user-card .user-card__name').textContent,
      type: $('#request-type').selectedOptions[0].text,
      subject: $('#request-subject').value.trim(),
      status: 'Pending',
      submitted: new Date().toLocaleDateString('en-US', { dateStyle: 'long' })
    });
    writeState('requests', requests);
    const successMessage = $('#request-success');
    requestForm.reset();
    successMessage.hidden = false;
    toast('Request submitted to Student Affairs.');
  });
})();
