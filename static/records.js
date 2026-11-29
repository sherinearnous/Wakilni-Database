const vehicleClass = document.querySelector('#vehicleType');
const bodyType = document.querySelector('#spec_bodyType');

function syncBodyTypes() {
  for (const option of bodyType.options) {
    if (!option.value) continue;
    option.disabled = !option.textContent.startsWith(vehicleClass.value + ' · ');
    option.hidden = option.disabled;
  }
  if (bodyType.selectedOptions[0]?.disabled) bodyType.value = '';
}

if (vehicleClass && bodyType) {
  vehicleClass.addEventListener('change', syncBodyTypes);
  syncBodyTypes();
}

document.querySelector('#add-line')?.addEventListener('click', () => {
  const sample = document.querySelector('.extra-line');
  const line = sample.cloneNode(true);
  for (const field of line.querySelectorAll('input, select')) field.value = '';
  document.querySelector('#extra-lines').append(line);
  line.querySelector('select').focus();
});
