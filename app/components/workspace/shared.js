// Prepended to every workspace script. The graph, the period control and the data feeds
// are separate Streamlit components; this store is how they reach each other in the page.
const store = () =>
  (window.__explore ??= { series: new Map(), notes: [], ws: null, onview: null, want: null });

// First index whose value is not below x, in an ascending array.
const lower = (a, x, lo = 0, hi = a.length) => {
  while (lo < hi) {
    const m = (lo + hi) >> 1;
    a[m] < x ? (lo = m + 1) : (hi = m);
  }
  return lo;
};

const DAY = 86400;
const two = (n) => String(n).padStart(2, "0");
const dateOf = (t) => new Date(t * 1000);
