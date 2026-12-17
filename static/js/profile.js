(function () {
  const { $, on } = window.Portal;
  const dialog = $('#edit-profile-dialog');

  on($('#edit-profile-btn'), 'click', () => dialog.showModal());
  on($('#edit-profile-cancel'), 'click', () => dialog.close());
})();
