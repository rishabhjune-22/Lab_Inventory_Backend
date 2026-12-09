(() => {
  const sidebar = document.getElementById('app-sidebar');
  const toggle = document.getElementById('menu-toggle');
  const close = document.getElementById('nav-close');
  const backdrop = document.getElementById('nav-backdrop');
  const workspace = document.getElementById('workspace');
  if (!sidebar || !toggle || !backdrop) return;
  document.documentElement.classList.add('js');
  function setOpen(open) {
    document.body.classList.toggle('nav-open', open);
    toggle.setAttribute('aria-expanded', String(open));
    backdrop.hidden = !open;
    workspace.inert = open;
    if (open) {
      sidebar.setAttribute('role', 'dialog');
      sidebar.setAttribute('aria-modal', 'true');
      (sidebar.querySelector('[aria-current="page"]') || sidebar.querySelector('a')).focus();
    } else {
      sidebar.removeAttribute('role');
      sidebar.removeAttribute('aria-modal');
      toggle.focus();
    }
  }
  toggle.addEventListener('click', () => setOpen(!document.body.classList.contains('nav-open')));
  if (close) close.addEventListener('click', () => setOpen(false));
  backdrop.addEventListener('click', () => setOpen(false));
  document.addEventListener('keydown', event => {
    if (!document.body.classList.contains('nav-open')) return;
    if (event.key === 'Escape') setOpen(false);
    if (event.key === 'Tab') {
      const controls = Array.from(sidebar.querySelectorAll('a, button')).filter(el => el.getClientRects().length);
      if (event.shiftKey && document.activeElement === controls[0]) { event.preventDefault(); controls.at(-1).focus(); }
      else if (!event.shiftKey && document.activeElement === controls.at(-1)) { event.preventDefault(); controls[0].focus(); }
    }
  });
  window.matchMedia('(min-width: 1051px)').addEventListener('change', event => {
    if (event.matches && document.body.classList.contains('nav-open')) setOpen(false);
  });
})();
