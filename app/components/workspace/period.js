// Presets and exact dates. A period inside the loaded window moves the graph at once, with
// no trip to the server; any other is asked for, and shown as its readings arrive.
const inputValue = (t) => {
  const d = dateOf(t);
  const day = `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`;
  return `${day}T${two(d.getHours())}:${two(d.getMinutes())}`;
};

export default function (component) {
  const S = store();
  const root = component.parentElement;
  const presets = [...root.querySelectorAll("[data-days]")];
  const [from, to] = root.querySelectorAll("input");
  const { span, win } = component.data; // what the streams hold, and what is loaded

  const show = (a, b) => {
    const lo = span ? Math.max(a, span[0]) : a;
    const hi = span ? Math.min(b, span[1]) : b;
    if (!(hi > lo)) return false;
    if (span && lo >= win[0] && hi <= win[1] && S.ws?.view) S.ws.go(a, b);
    else {
      S.want = [a, b];
      component.setTriggerValue("window", { a: lo, b: hi });
    }
    return true;
  };
  presets.forEach((button) => {
    const days = +button.dataset.days;
    button.disabled = !days && !span;
    button.onclick = () => {
      const end = span ? span[1] : Date.now() / 1000;
      days ? show(end - days * DAY, end) : show(...span);
    };
  });
  const typed = () => {
    const ok = show(new Date(from.value) / 1000, new Date(to.value) / 1000);
    for (const e of [from, to]) e.setAttribute("aria-invalid", !ok);
  };
  from.onchange = to.onchange = typed;

  S.onview = (view, dom, last) => {
    const width = view[1] - view[0];
    const whole = span && dom[0] <= span[0] + 60 && dom[1] >= span[1] - 60;
    for (const button of presets) {
      const days = +button.dataset.days * DAY;
      const on = days
        ? Math.abs(width - days) < 60 && Math.abs(view[1] - last) < 60
        : whole && Math.abs(width - (dom[1] - dom[0])) < 60;
      button.setAttribute("aria-pressed", !!on);
    }
    for (const [input, t] of [
      [from, view[0]],
      [to, view[1]],
    ])
      if (input.getRootNode().activeElement !== input) {
        input.value = inputValue(t);
        input.removeAttribute("aria-invalid");
      }
  };
  if (S.ws?.view) S.onview(S.ws.view, S.ws.dom, S.ws.last);
  else S.onview(win, win, win[1]);
}
