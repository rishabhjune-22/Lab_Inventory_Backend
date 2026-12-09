const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const listeners = {};
const scan = {value: '', focus() {}, addEventListener(name, callback) { listeners[name] = callback; }};
const codes = {value: ''};
const status = {textContent: ''};
const add = {addEventListener(name, callback) { listeners.click = callback; }};
const elements = {scan, id_codes: codes, 'scan-status': status, 'add-scan': add};
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../static/inventory/scan.js'), 'utf8'), {document: {getElementById: id => elements[id]}});
function enter(value) {
  scan.value = value;
  let prevented = false;
  listeners.keydown({key: 'Enter', preventDefault() { prevented = true; }});
  assert.equal(prevented, true, 'The scanner Enter must never submit the issue form');
}
enter('TYP-000001'); enter('TYP-000001'); enter('TYP-000001');
assert.equal(codes.value, 'TYP-000001 x 3');
enter('TYP-000002'); enter('typ-000002');
assert.equal(codes.value, 'TYP-000001 x 3\nTYP-000002 x 2');
assert.match(status.textContent, /5 units in this issue/);
const before = codes.value;
enter('PKT-000001');
assert.equal(codes.value, before, 'Old packet barcodes must not be interpreted as common item-type scans');
codes.value = 'TYP-000001\nTYP-000001 x 4';
enter('TYP-000001');
assert.equal(codes.value, 'TYP-000001 x 6');
console.log('Repeated scans, manual quantities, keyboard-style Enter and legacy-barcode rejection passed.');
