(function () {
  var saved = localStorage.getItem('vexel-theme');
  if (saved && saved !== 'auto') document.documentElement.setAttribute('data-theme', saved);
  window.toggleTheme = function () {
    var current = document.documentElement.getAttribute('data-theme');
    var next;
    if (current === 'dark') next = 'light';
    else if (current === 'light') next = 'auto';
    else next = 'dark';
    if (next === 'auto') {
      document.documentElement.removeAttribute('data-theme');
      localStorage.setItem('vexel-theme', 'auto');
    } else {
      document.documentElement.setAttribute('data-theme', next);
      localStorage.setItem('vexel-theme', next);
    }
  };
})();
