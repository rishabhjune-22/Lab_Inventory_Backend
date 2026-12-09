const course = document.getElementById('id_course');
const branch = document.getElementById('id_branch');
const specialization = document.getElementById('id_specialization');
const branchData = document.getElementById('branch-options');
const specializationData = document.getElementById('specialization-options');
if (course && branch && specialization && branchData && specializationData) {
  const branches = JSON.parse(branchData.textContent);
  const specializations = JSON.parse(specializationData.textContent);
  const submit = course.form.querySelector('button[type="submit"]');
  function refreshSpecializations(restore) {
    const previous = restore ? specialization.value : '';
    const matches = specializations.filter(item =>
      String(item.course_id) === course.value && String(item.academic_branch_id) === branch.value
    );
    specialization.replaceChildren(new Option(matches.length ? 'No specialization / not applicable' : 'No specialization available', ''));
    for (const item of matches) specialization.add(new Option(item.name, String(item.id)));
    if (Array.from(specialization.options).some(option => option.value === previous)) specialization.value = previous;
    specialization.disabled = !course.value || !branch.value || matches.length === 0;
    if (submit) submit.disabled = !course.value || !branch.value;
  }
  function refreshBranches(restore) {
    const previous = restore ? branch.value : '';
    const matches = branches.filter(item => item.course_ids.map(String).includes(course.value));
    branch.replaceChildren(new Option(!course.value ? 'Select a course first' : matches.length ? 'Select branch / discipline' : 'No branches configured for this course', ''));
    for (const item of matches) branch.add(new Option(item.name, String(item.id)));
    if (Array.from(branch.options).some(option => option.value === previous)) branch.value = previous;
    branch.disabled = !course.value || matches.length === 0;
    refreshSpecializations(restore);
  }
  course.addEventListener('change', () => refreshBranches(false));
  branch.addEventListener('change', () => refreshSpecializations(false));
  refreshBranches(true);
}
