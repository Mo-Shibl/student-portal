(function () {
  const { $, on, toast, valid, readState, writeState } = window.Portal;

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
