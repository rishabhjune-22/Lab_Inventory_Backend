(() => {
  const scan = document.getElementById('scan');
  const codes = document.getElementById('id_codes');
  const status = document.getElementById('scan-status');
  if (!scan || !codes) return;
  function addScan() {
    const value = scan.value.trim().toUpperCase();
    if (!/^TYP-\d{6,12}$/.test(value)) { status.textContent = 'Scan or type a shared TYP barcode.'; return; }
    const totals = new Map();
    for (const line of codes.value.split(/\r?\n/)) {
      if (!line.trim()) continue;
      const match = line.trim().toUpperCase().match(/^(TYP-\d{6,12})(?:\s*[X×*]\s*(\d+))?$/);
      if (!match) { status.textContent = 'Correct the existing barcode list before adding a scan.'; return; }
      totals.set(match[1], (totals.get(match[1]) || 0) + Number(match[2] || 1));
    }
    totals.set(value, (totals.get(value) || 0) + 1);
    codes.value = Array.from(totals, ([code, quantity]) => `${code} x ${quantity}`).join('\n');
    status.textContent = `${value}: ${totals.get(value)} unit(s). ${Array.from(totals.values()).reduce((a, b) => a + b, 0)} units in this issue.`;
    scan.value = ''; scan.focus();
  }
  scan.addEventListener('keydown', event => { if (event.key === 'Enter') { event.preventDefault(); addScan(); } });
  document.getElementById('add-scan').addEventListener('click', addScan);
})();
