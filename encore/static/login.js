// The sign-in page: sends the password and goes back to the page that asked for it.
const form = document.getElementById('login'), problem = document.getElementById('problem'), button = document.getElementById('submit');

form.onsubmit = async event => {
  event.preventDefault();
  problem.textContent = '';
  button.disabled = true;
  try {
    const res = await fetch('/api/login', { method: 'POST', headers: { 'X-Encore': '1', 'Content-Type': 'application/json' },
      body: JSON.stringify({ password: document.getElementById('password').value }) });
    // The server's safe_next() has already checked it's one of Encore's own pages.
    const next = form.dataset.next || '/';
    if (res.ok) return location.replace(/^\/(?![\/\\])/.test(next) ? next : '/');
    problem.textContent = (await res.json()).error || 'That didn’t work.';
  } catch { problem.textContent = 'Encore isn’t answering.'; }
  button.disabled = false;
};
