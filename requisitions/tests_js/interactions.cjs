const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../static/requisitions/interactions.js'), 'utf8');
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));

// Model DOM ownership: inserting a node moves it out of its source parent.
function stockCell(text) {
  const node = value => ({textContent: value, parent: null, cloneNode() { return node(this.textContent); }});
  const cell = {
    childNodes: [],
    replaceChildren(...nodes) {
      this.childNodes.forEach(child => { child.parent = null; });
      for (const child of nodes) {
        if (child.parent) child.parent.childNodes = child.parent.childNodes.filter(existing => existing !== child);
        child.parent = this;
      }
      this.childNodes = nodes;
    },
    get textContent() { return this.childNodes.map(child => child.textContent).join(''); },
  };
  cell.replaceChildren(node(text));
  return cell;
}

function environment() {
  const listeners = {}, posts = [];
  let fail = false, networkFailure = false, notice = null, replacements = 0;
  const button = () => ({disabled: false, dataset: {}});
  const makeForm = (action, autosave = false) => {
    const quantity = {name: 'quantity', value: '10'};
    const token = {value: 'original-token'};
    const notes = {value: 'Keep these notes'};
    const status = {textContent: 'Saved', classList: {toggle() {}}};
    const submit = button();
    const form = {
      action: `http://localhost${action}`, method: 'post', isConnected: true, dataset: {}, quantity, token, notes, status, submit,
      reportValidity: () => Number(quantity.value) > 0,
      setAttribute() {}, removeAttribute() {},
      hasAttribute: name => (name === 'data-autosave' && autosave) || (name === 'data-keep-content' && action.includes('/add/')),
      matches: () => true,
      closest: selector => selector === 'tr' ? form.row || null : selector === '.product-card' ? form.card || null : (selector === '[data-cart-checkout]' && action.endsWith('/checkout/') ? checkout : null),
      querySelector: selector => ({'[name="quantity"]': quantity, '[name="token"]': token, '.save-status': status, 'button[type="submit"]': submit})[selector] || null,
      querySelectorAll: () => [submit],
    };
    quantity.closest = () => form;
    return form;
  };
  const makeCard = empty => ({
    stock: stockCell(empty ? 'Out of stock' : 'In stock'),
    classList: {toggle() {}, contains: () => empty},
    querySelector() { return this.stock; },
  });
  const add = makeForm('/requester/cart/add/1/');
  add.card = makeCard(false);
  const update = makeForm('/requester/cart/1/update/', true);
  const submit = makeForm('/requester/cart/checkout/');
  const remove = makeForm('/requester/cart/1/remove/');
  const stock = stockCell('Available');
  const allocations = stockCell('Allocated: original');
  update.row = remove.row = {querySelector: selector => selector === '[data-stock-check]' ? stock : allocations};
  const warning = {replaceChildren() {}};
  const checkout = {querySelector: selector => selector === '[data-cart-warning]' ? warning : submit.submit};
  const main = {
    prepend(el) { notice = el; },
    replaceWith() { replacements++; },
  };
  const count = {textContent: '1'};
  let cartBadge = {replaceWith(el) { cartBadge = el; }};
  const document = {
    addEventListener: (name, listener) => { listeners[name] = listener; },
    getElementById: id => id === 'main-content' ? main : notice,
    createElement: () => ({setAttribute() {}}),
    querySelector: selector => {
      if (selector === '.header-cart') return cartBadge;
      if (selector === '.nav-count') return count;
      if (selector === '[data-cart-checkout]') return checkout;
      if (selector.includes('[data-autosave]')) return ['pending', 'error'].includes(update.dataset.saveState) ? update : null;
      return null;
    },
    querySelectorAll: selector => selector === 'form' ? [update, remove, submit, add] : selector.includes('[data-cart-checkout]') ? [submit.submit] : [],
  };
  class Data {
    constructor(form) { this.values = new Map([['token', form.token.value], ['quantity', form.quantity.value], ['notes', form.notes.value]]); }
    append(name, value) { this.values.set(name, value); }
    [Symbol.iterator]() { return this.values.entries(); }
  }
  const page = sequence => {
    const freshAdd = makeForm('/requester/cart/add/1/');
    freshAdd.card = makeCard(fail);
    freshAdd.submit.disabled = fail;
    freshAdd.quantity.disabled = fail;
    const freshUpdate = makeForm('/requester/cart/1/update/', true);
    freshUpdate.token.value = `update-token-${sequence}`;
    const freshSubmit = makeForm('/requester/cart/checkout/');
    const freshRemove = makeForm('/requester/cart/1/remove/');
    const freshStock = stockCell(fail ? 'Stock is no longer available' : 'Available');
    const freshAllocations = stockCell(`Allocated: ${sequence}`);
    freshUpdate.row = freshRemove.row = {querySelector: selector => selector === '[data-stock-check]' ? freshStock : freshAllocations};
    freshSubmit.token.value = `revision-${sequence}`;
    const error = {textContent: 'Stock is no longer available'};
    const content = {
      querySelector: () => fail ? error : null,
      querySelectorAll: () => fail ? [error] : [],
    };
    return {
      title: 'My cart', head: {prepend() {}}, createElement: () => ({}),
      getElementById: () => content,
      querySelectorAll: selector => selector === 'form' ? [freshUpdate, freshRemove, freshSubmit, freshAdd] : [],
      querySelector: selector => {
        if (selector === '.app-sidebar') return {};
        if (selector === '.header-cart') return {replaceWith() {}};
        if (selector === '.nav-count') return {textContent: String(sequence)};
        if (selector === '[data-cart-checkout]') return {querySelector: sel => sel === '[data-cart-warning]' ? {childNodes: []} : {disabled: fail}};
        return null;
      },
    };
  };
  const context = {
    window: {fetch: true, FormData: Data, addEventListener() {}}, document,
    location: {href: 'http://localhost/requester/cart/', pathname: '/requester/cart/', reload() {}},
    history: {pushState() {}}, URL, URLSearchParams, FormData: Data, setTimeout, clearTimeout,
    DOMParser: class { parseFromString(value) { return value; } },
    fetch: async (url, options) => {
      posts.push({url: String(url), data: Object.fromEntries(options.body)});
      if (networkFailure) throw new Error('Connection failed');
      return {ok: true, url: 'http://localhost/requester/cart/', text: async () => page(posts.length)};
    },
  };
  vm.runInNewContext(source, context);
  return {
    update, submit, posts, count, stock, add, allocations,
    get notice() { return notice; }, get replacements() { return replacements; },
    set fail(value) { fail = value; }, set networkFailure(value) { networkFailure = value; },
    edit(value) { update.quantity.value = value; listeners.input({target: update.quantity}); },
    submitForm(form) { listeners.submit({target: form, preventDefault() {}}); },
  };
}

(async () => {
  const automatic = environment();
  automatic.edit('11'); automatic.edit('12'); automatic.edit('13');
  await pause(650);
  assert.equal(automatic.posts.length, 1, 'Rapid edits should debounce to one save');
  assert.equal(automatic.posts[0].data.quantity, '13');
  assert.equal(automatic.update.token.value, 'update-token-1');
  assert.equal(automatic.submit.token.value, 'revision-1');
  assert.equal(automatic.submit.notes.value, 'Keep these notes');
  assert.equal(automatic.update.status.textContent, 'Saved');
  assert.equal(automatic.allocations.textContent, 'Allocated: 1', 'Quantity changes should refresh the allocated barcode list in place');
  assert.equal(automatic.stock.textContent, 'Available', 'Quantity and remove forms must not clear their shared stock-status cell');
  assert.equal(automatic.replacements, 0, 'Saving must preserve the live input form');
  automatic.edit('14');
  automatic.submitForm(automatic.submit);
  automatic.submitForm(automatic.submit);
  await pause(40);
  assert.equal(automatic.posts.length, 3, 'Flush the edit before exactly one checkout');
  assert.equal(automatic.posts[1].data.quantity, '14');
  assert.equal(automatic.stock.textContent, 'Available', 'Repeated quantity changes must retain the stock badge');
  assert.equal(automatic.posts[2].data.token, 'revision-2', 'Checkout must use the freshly saved revision');
  assert.equal(automatic.replacements, 1);

  const invalid = environment();
  invalid.fail = true;
  invalid.edit('20');
  await pause(650);
  assert.equal(invalid.update.dataset.saveState, 'error');
  assert.equal(invalid.stock.textContent, 'Stock is no longer available', 'Stock warnings must survive the same shared-cell update');
  assert.equal(invalid.submit.submit.disabled, true);
  invalid.submitForm(invalid.submit);
  await pause(30);
  assert.equal(invalid.posts.length, 1, 'An unsuccessful save must block checkout');
  invalid.fail = false;
  invalid.edit('5');
  await pause(650);
  assert.equal(invalid.update.dataset.saveState, 'saved');
  assert.equal(invalid.stock.textContent, 'Available', 'Recovery should restore the stock badge');
  assert.equal(invalid.submit.submit.disabled, false);

  const offline = environment();
  offline.networkFailure = true;
  offline.edit('6');
  await pause(650);
  assert.equal(offline.update.dataset.saveState, 'error');
  assert.match(offline.notice.textContent, /Connection failed/);
  assert.equal(offline.submit.submit.disabled, true);
  const soldOut = environment();
  soldOut.fail = true;
  soldOut.submitForm(soldOut.add);
  await pause(40);
  assert.equal(soldOut.add.submit.disabled, true, 'A stock refresh must keep the order action disabled after the request finishes');
  assert.equal(soldOut.add.quantity.disabled, true);
  assert.equal(soldOut.add.card.stock.textContent, 'Out of stock');
  assert.equal(soldOut.replacements, 0, 'Stock badges and buttons should update without a page replacement');
  console.log('Autosave, stock badge preservation, disabled out-of-stock actions, checkout ordering, validation and connection failure checks passed.');
})().catch(error => { console.error(error); process.exitCode = 1; });
