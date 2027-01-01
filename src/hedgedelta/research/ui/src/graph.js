// Colours and shapes of what the globe shows.
export const COLOR = { company: "#ffa64d", person: "#5cb8ff", firm: "#d77cff", news: "#fff3d6", market: "#b8c2e6", project: "#3fe0b0", move: "#9aa3c7", action: "#9aa3c7", meeting: "#9aa3c7", filing: "#9aa3c7", sector: "#b8c2e6", signal: "#ffe08a" };

export function shape(c, kind, x, y, r) {
  c.beginPath();
  const poly = (n, a) => { for (let i = 0; i < n; i++) c[i ? "lineTo" : "moveTo"](x + r * Math.cos(a + i * 2 * Math.PI / n), y + r * Math.sin(a + i * 2 * Math.PI / n)); c.closePath(); };
  if (kind === "company") c.arc(x, y, r, 0, 7);
  else if (kind === "person") poly(4, 0);
  else if (kind === "firm") c.roundRect(x - r * .82, y - r * .82, r * 1.64, r * 1.64, r * .2);
  else if (kind === "project") poly(6, 0);
  else if (kind === "news") { for (let i = 0; i < 10; i++) { const q = i % 2 ? r * .5 : r * 1.15, a = -Math.PI / 2 + i * Math.PI / 5; c[i ? "lineTo" : "moveTo"](x + q * Math.cos(a), y + q * Math.sin(a)); } c.closePath(); }
  else if (kind === "market" || kind === "sector") poly(8, Math.PI / 8);
  else if (kind === "signal") poly(5, -Math.PI / 2);
  else if (kind === "move") poly(3, -Math.PI / 2);
  else if (kind === "action") poly(3, Math.PI / 2);
  else if (kind === "meeting") c.rect(x - r, y - r * .55, r * 2, r * 1.1);
  else c.rect(x - r * .6, y - r * .9, r * 1.2, r * 1.8);
}
