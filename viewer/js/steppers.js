// Step buttons beside every slider: ‹ › move it by one step, « » by ten. A slider's step is its own `step`, or
// `data-small` when one step of the bar is finer than a useful click (the section position: 0.5 µm bar, 1 µm click).
// A button sets the value and sends the slider's own `input` and `change` events, so the code behind it does not change.
// Holding a button repeats.

const BUTTONS = [
  ['«', -10, 'Back 10 steps'],
  ['‹', -1, 'Back 1 step'],
  ['›', 1, 'On 1 step'],
  ['»', 10, 'On 10 steps'],
];

const decimals = (x) => (String(x).split('.')[1] ?? '').length;

export function stepSlider(input, steps) {
  if (input.disabled) return false;
  const min = Number(input.min || 0),
    max = Number(input.max || 100),
    step = Number(input.dataset.small || input.step || 1) || 1;
  const v = Number(input.value),
    next = Math.min(max, Math.max(min, v + steps * step));
  const rounded = Number(next.toFixed(Math.max(decimals(step), decimals(input.step || 1), decimals(min))));
  if (rounded === v) return false;
  input.value = String(rounded);
  input.dispatchEvent(new Event('input', { bubbles: true }));
  input.dispatchEvent(new Event('change', { bubbles: true }));
  return true;
}

function button(input, [text, steps, title]) {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = `step-button ${Math.abs(steps) > 1 ? 'big' : 'small'}`;
  b.textContent = text;
  b.title = title;
  b.dataset.steps = String(steps);
  b.setAttribute('aria-label', `${title}${input.id ? ` (${input.id})` : ''}`);
  let timer = null;
  const stop = () => {
    clearTimeout(timer);
    timer = null;
  };
  b.addEventListener('pointerdown', (e) => {
    e.stopPropagation();
    if (e.button !== 0) return;
    stop();
    const go = (wait) => {
      if (!stepSlider(input, steps)) return stop();
      timer = setTimeout(() => go(70), wait);
    };
    go(400);
  });
  for (const ev of ['pointerup', 'pointerleave', 'pointercancel', 'blur']) b.addEventListener(ev, stop);
  // a keyboard press (Enter, Space) is a click without a pointer
  b.addEventListener('click', (e) => {
    if (e.detail === 0) stepSlider(input, steps);
  });
  return b;
}

export function addSteppers(root = document) {
  for (const input of root.querySelectorAll('input[type="range"]')) {
    if (input.closest('.range-steps')) continue;
    const box = document.createElement('span');
    box.className = 'range-steps';
    input.replaceWith(box);
    const [back10, back1, on1, on10] = BUTTONS.map((b) => button(input, b));
    box.append(back10, back1, input, on1, on10);
  }
}
