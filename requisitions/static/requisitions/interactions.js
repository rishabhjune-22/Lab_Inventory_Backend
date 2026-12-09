/* Progressive enhancement: Django remains responsible for validation and stock changes. */
(() => {
  if (!window.fetch || !window.FormData) return;
  let queue = Promise.resolve();
  const timers = new Map();
  const enqueue = job => { queue = queue.then(job).catch(error => notify(error.message, true)); };
  const matchingForm = (root, action) => Array.from(root.querySelectorAll('form')).find(form => form.action === action);

  function notify(message, error = false) {
    let region = document.getElementById('async-notice');
    if (!region) {
      region = document.createElement('div');
      region.id = 'async-notice';
      document.getElementById('main-content').prepend(region);
    }
    region.className = `notice${error ? ' error' : ''}`;
    region.setAttribute('role', error ? 'alert' : 'status');
    region.textContent = message;
  }

  function cartControls() {
    const pending = document.querySelector('[data-autosave][data-save-state="pending"], [data-autosave][data-save-state="error"]');
    document.querySelectorAll('[data-cart-checkout] button[type="submit"]').forEach(button => {
      if (!button.dataset.stockReady) button.dataset.stockReady = String(!button.disabled);
      button.disabled = Boolean(pending) || button.dataset.stockReady !== 'true';
    });
  }

  function saveStatus(form, state, text) {
    form.dataset.saveState = state;
    const status = form.querySelector('.save-status');
    if (status) { status.textContent = text; status.classList.toggle('shortage', state === 'error'); }
    cartControls();
  }

  function syncShell(page) {
    const cart = document.querySelector('.header-cart');
    const updated = page.querySelector('.header-cart');
    if (cart && updated) cart.replaceWith(updated);
    const count = document.querySelector('.nav-count');
    const nextCount = page.querySelector('.nav-count');
    if (count && nextCount) count.textContent = nextCount.textContent;
  }

  async function readPage(response) {
    if (!response.ok) throw new Error('This action could not be completed. Please try again.');
    const page = new DOMParser().parseFromString(await response.text(), 'text/html');
    const base = page.createElement('base');
    base.href = response.url;
    page.head.prepend(base);
    if (!page.querySelector('.app-sidebar')) throw new Error('Your session has expired. Sign in again before continuing.');
    if (!page.getElementById('main-content')) throw new Error('The page could not be updated. Please try again.');
    return page;
  }

  function replacePage(page, url, push = false, queryChanged = false) {
    const main = page.getElementById('main-content');
    document.getElementById('main-content').replaceWith(main);
    document.title = page.title;
    const next = new URL(url);
    if (push && (next.pathname !== location.pathname || next.search !== location.search || queryChanged)) history.pushState({}, '', next);
    document.querySelectorAll('.side-link').forEach(link => {
      const active = new URL(link.href).pathname === next.pathname;
      link.classList.toggle('is-active', active);
      if (active) link.setAttribute('aria-current', 'page'); else link.removeAttribute('aria-current');
    });
    const crumb = document.querySelector('.breadcrumbs');
    if (crumb && page.querySelector('.breadcrumbs')) crumb.replaceChildren(...page.querySelector('.breadcrumbs').childNodes);
    syncShell(page);
    cartControls();
  }

  async function send(form, submitter, autosave = false) {
    if (!form.isConnected) return;
    if (!form.reportValidity()) {
      if (autosave) saveStatus(form, 'error', 'Enter a valid quantity');
      return;
    }
    if (!autosave && form.closest('[data-cart-checkout]') && document.querySelector('[data-autosave][data-save-state="error"]')) {
      notify('Fix the quantity that could not be saved before submitting your request.', true);
      return;
    }
    const action = submitter?.getAttribute('formaction') ? new URL(submitter.getAttribute('formaction'), location.href).href : form.action;
    const quantity = form.querySelector('[name="quantity"]')?.value;
    const data = new FormData(form);
    if (submitter?.name) data.append(submitter.name, submitter.value);
    const method = form.method.toUpperCase();
    const target = new URL(action);
    if (method === 'GET') target.search = new URLSearchParams(data).toString();
    const buttons = Array.from(form.querySelectorAll('button[type="submit"], button:not([type])'));
    const disabledAfter = new Map(buttons.map(button => [button, button.disabled]));
    buttons.forEach(button => { button.disabled = true; });
    form.setAttribute('aria-busy', 'true');
    if (autosave) saveStatus(form, 'pending', 'Saving…');
    try {
      const response = await fetch(target, {
        method, body: method === 'GET' ? undefined : data,
        credentials: 'same-origin', headers: {'X-Requested-With': 'XMLHttpRequest'},
      });
      const page = await readPage(response);
      const main = page.getElementById('main-content');
      const error = main.querySelector('.notice.error, .errorlist');
      const notices = Array.from(main.querySelectorAll('.notice')).map(el => el.textContent.trim()).join(' ');
      syncShell(page);
      if (autosave) {
        // Refresh every mutation token and checkout revision without replacing inputs being edited.
        document.querySelectorAll('form').forEach(current => {
          const fresh = matchingForm(page, current.action);
          const token = current.querySelector('[name="token"]');
          const freshToken = fresh?.querySelector('[name="token"]');
          if (token && freshToken) token.value = freshToken.value;
          // Both forms share the row; clone status and allocation nodes for each pass.
          for (const selector of ['[data-stock-check]', '[data-cart-barcodes]']) {
            const cell = current.closest('tr')?.querySelector(selector);
            const freshCell = fresh?.closest('tr')?.querySelector(selector);
            if (cell && freshCell) cell.replaceChildren(...Array.from(freshCell.childNodes, node => node.cloneNode(true)));
          }
          const input = current.querySelector('[name="quantity"]');
          const freshInput = fresh?.querySelector('[name="quantity"]');
          if (input && freshInput) input.max = freshInput.max;
        });
        const checkout = document.querySelector('[data-cart-checkout]');
        const freshCheckout = page.querySelector('[data-cart-checkout]');
        if (checkout && freshCheckout) {
          const button = checkout.querySelector('button[type="submit"]');
          button.dataset.stockReady = String(!freshCheckout.querySelector('button[type="submit"]').disabled);
          const warning = checkout.querySelector('[data-cart-warning]');
          const freshWarning = freshCheckout.querySelector('[data-cart-warning]');
          if (warning && freshWarning) warning.replaceChildren(...freshWarning.childNodes);
        }
        const changed = form.querySelector('[name="quantity"]').value !== quantity;
        saveStatus(form, changed ? 'pending' : (error ? 'error' : 'saved'), changed ? 'Waiting to save…' : (error ? 'Could not save' : 'Saved'));
        if (error) notify(notices || error.textContent, true);
      } else if (form.hasAttribute('data-keep-content') && action === form.action) {
        const fresh = matchingForm(page, form.action);
        const token = fresh?.querySelector('[name="token"]');
        if (token) form.querySelector('[name="token"]').value = token.value;
        const card = form.closest('.product-card');
        const freshCard = fresh?.closest('.product-card');
        if (card && freshCard) {
          const stock = card.querySelector('.product-stock');
          const freshStock = freshCard.querySelector('.product-stock');
          if (stock && freshStock) stock.replaceChildren(...Array.from(freshStock.childNodes, node => node.cloneNode(true)));
          card.classList.toggle('out-of-stock', freshCard.classList.contains('out-of-stock'));
          const quantityInput = form.querySelector('[name="quantity"]');
          const freshQuantity = fresh.querySelector('[name="quantity"]');
          if (quantityInput && freshQuantity) {
            quantityInput.disabled = freshQuantity.disabled;
            quantityInput.max = freshQuantity.max;
          }
          const freshButtons = Array.from(fresh.querySelectorAll('button[type="submit"], button:not([type])'));
          buttons.forEach((button, index) => { disabledAfter.set(button, freshButtons[index]?.disabled ?? button.disabled); });
        }
        notify(notices || 'Cart updated.', Boolean(error));
      } else {
        replacePage(page, response.url, true, method === 'GET');
        if (error) main.querySelector('.errorlist, .notice.error')?.scrollIntoView({block: 'nearest'});
      }
    } catch (error) {
      if (autosave) saveStatus(form, 'error', 'Not saved. Change quantity to retry.');
      notify(`${error.message} If the connection failed, check your cart or requests before retrying.`, true);
    } finally {
      form.removeAttribute('aria-busy');
      buttons.forEach(button => { button.disabled = disabledAfter.get(button); });
      cartControls();
    }
  }

  function schedule(form) {
    clearTimeout(timers.get(form));
    saveStatus(form, 'pending', 'Waiting to save…');
    timers.set(form, setTimeout(() => { timers.delete(form); enqueue(() => send(form, null, true)); }, 500));
  }
  function flush() {
    timers.forEach((timer, form) => { clearTimeout(timer); enqueue(() => send(form, null, true)); });
    timers.clear();
  }
  document.addEventListener('input', event => {
    const form = event.target.closest('form[data-autosave]');
    if (form && event.target.name === 'quantity') schedule(form);
  });
  document.addEventListener('change', event => {
    const form = event.target.closest('form[data-autosave]');
    if (form && event.target.name === 'quantity') schedule(form);
  });
  document.addEventListener('submit', event => {
    const form = event.target;
    if (!form.matches('form[data-async], form[data-autosave]')) return;
    event.preventDefault();
    const submitter = event.submitter;
    if (form.hasAttribute('data-autosave')) {
      clearTimeout(timers.get(form));
      timers.delete(form);
      enqueue(() => send(form, null, true));
      return;
    }
    flush();
    if (!form.hasAttribute('data-autosave')) {
      if (form.dataset.queued === 'true') return;
      form.dataset.queued = 'true';
      enqueue(async () => {
        try { await send(form, submitter); } finally { delete form.dataset.queued; }
      });
    }
  });
  window.addEventListener('popstate', () => {
    flush();
    const target = location.href;
    enqueue(async () => {
      const response = await fetch(target, {credentials: 'same-origin', headers: {'X-Requested-With': 'XMLHttpRequest'}});
      replacePage(await readPage(response), response.url);
    });
  });
})();
