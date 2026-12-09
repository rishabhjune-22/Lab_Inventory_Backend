// Delegation also works when validation returns an updated form in place.
document.addEventListener('click', event => {
  const button = event.target.closest('#add-line');
  if (!button) return;
  const total = document.getElementById('id_lines-TOTAL_FORMS');
  const maximum = Number(document.getElementById('id_lines-MAX_NUM_FORMS').value);
  const index = Number(total.value);
  if (index >= maximum) return;
  const template = document.getElementById('empty-request-line').innerHTML.replace(/__prefix__/g, String(index));
  document.getElementById('request-lines').insertAdjacentHTML('beforeend', template);
  total.value = String(index + 1);
  button.disabled = index + 1 >= maximum;
});
