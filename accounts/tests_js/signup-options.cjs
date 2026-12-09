const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
class Option {
  constructor(text, value) { this.text = text; this.value = value; }
}
class Select {
  constructor(options = [], selected = '') { this.options = options; this.value = selected; this.listeners = {}; this.disabled = false; }
  replaceChildren(...options) { this.options = options; this.value = options[0]?.value || ''; }
  add(option) { this.options.push(option); }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  change(value) { this.value = value; this.listeners.change(); }
}
const course = new Select([new Option('A', '1'), new Option('B', '2'), new Option('Conversion', '3')], '1');
const branch = new Select([new Option('Branch A', '11')], '11');
const specialization = new Select([new Option('Spec A', '101')], '101');
const submit = {disabled: false};
course.form = {querySelector: () => submit};
const data = {
  id_course: course, id_branch: branch, id_specialization: specialization,
  'branch-options': {textContent: JSON.stringify([
    {id: 11, name: 'Branch A', course_ids: [1]}, {id: 22, name: 'Branch B', course_ids: [2, 3]}
  ])},
  'specialization-options': {textContent: JSON.stringify([
    {id: 101, name: 'Spec A', course_id: 1, academic_branch_id: 11},
    {id: 202, name: 'Spec B', course_id: 2, academic_branch_id: 22}
  ])}
};
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../static/accounts/signup-options.js'), 'utf8'), {
  document: {getElementById: id => data[id]}, Option
});
assert.equal(branch.value, '11');
assert.equal(specialization.value, '101'); // Restore valid choices after a failed password submission.
course.change('2');
assert.equal(branch.value, '');
assert.equal(specialization.value, '');
assert.equal(submit.disabled, true);
assert.deepEqual(branch.options.map(o => o.value), ['', '22']);
branch.change('22');
assert.deepEqual(specialization.options.map(o => o.value), ['', '202']);
assert.equal(submit.disabled, false);
specialization.value = '202';
branch.change('');
assert.equal(specialization.value, '');
assert.equal(submit.disabled, true);
course.change('3');
branch.change('22');
assert.equal(specialization.disabled, true); // Optional specialization for a conversion course.
assert.equal(submit.disabled, false);
course.change('');
assert.equal(branch.disabled, true);
assert.equal(branch.value, '');
assert.equal(specialization.value, '');
assert.equal(submit.disabled, true);
process.stdout.write('Dependent signup dropdown checks passed.\n');
