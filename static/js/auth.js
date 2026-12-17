(function () {
  const { $, on } = window.Portal;

  on($('#login-form'), 'submit', event => {
    event.preventDefault();
    const hasCredentials = $('#university-id').value.trim() && $('#password').value;
    const error = $('#login-error');
    error.hidden = Boolean(hasCredentials);
    error.textContent = 'Enter your University ID and password.';
    if (hasCredentials) window.location.href = 'student-home.html';
  });
})();
