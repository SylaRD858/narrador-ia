// Utilidades compartidas. Todo el HTML pasa por `h`, que escapa los valores.
export const esc = (x) => String(x ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
class Crudo { constructor(t) { this.t = t; } toString() { return this.t; } }
export const crudo = (t) => new Crudo(t);
const poner = (v) => v instanceof Crudo ? v.t : Array.isArray(v) ? v.map(poner).join("") : v === false || v == null ? "" : esc(v);
export const h = (s, ...v) => new Crudo(s.reduce((a, t, i) => a + t + (i < v.length ? poner(v[i]) : ""), ""));
export const $ = (s, r = document) => r.querySelector(s);
export const $$ = (s, r = document) => [...r.querySelectorAll(s)];
export const pinta = (el, html) => { if (el && el._html !== String(html)) { el._html = String(html); el.innerHTML = String(html); } };

export async function api(ruta, metodo = "GET", cuerpo) {
  const op = { method: metodo };
  if (cuerpo instanceof FormData) op.body = cuerpo;
  else if (cuerpo !== undefined) { op.body = JSON.stringify(cuerpo); op.headers = { "Content-Type": "application/json" }; }
  let r;
  try { r = await fetch("/api/" + ruta, op); } catch { throw new Error("El sistema no responde. ¿Está abierto?"); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) {
    const e = new Error(typeof d.detail === "string" ? d.detail : "Revise los datos del formulario");
    e.codigo = r.status;
    throw e;
  }
  return d;
}

// WebSocket que se reconecta solo.
export function enlace(ruta, alRecibir, alEstado = () => {}) {
  let ws, espera = 500;
  const abrir = () => {
    ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + ruta);
    ws.onopen = () => { espera = 500; alEstado(true); };
    ws.onmessage = (e) => { const m = JSON.parse(e.data); alRecibir(m.t, m.d); };
    ws.onclose = (e) => { alEstado(false, e.code); if (e.code !== 4401) setTimeout(abrir, espera = Math.min(espera * 1.7, 6000)); };
  };
  abrir();
  return { enviar: (o) => ws.readyState === 1 && ws.send(JSON.stringify(o)) };
}

export const esBate = (d) => d === "beisbol" || d === "softbol";
export const DEPORTES = { beisbol: "Béisbol", softbol: "Sóftbol", baloncesto: "Baloncesto", generico: "Otro deporte" };
export const deporteDe = (l) => l.deporte_nombre || (l.reglas_json && JSON.parse(l.reglas_json).deporte_nombre) || DEPORTES[l.deporte];
export const hora = (x) => { if (!x) return ""; const [a, m] = x.split(":"); return `${a % 12 || 12}:${m} ${a < 12 ? "a. m." : "p. m."}`; };
export const DIAS = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"];
export const dia = (f) => DIAS[new Date(f + "T12:00").getDay()];
export const fecha = (f) => { const [a, m, d] = (f || "").slice(0, 10).split("-"); return d ? `${+d} ${"ene feb mar abr may jun jul ago sep oct nov dic".split(" ")[m - 1]} ${a}` : ""; };
export const periodo = (d, e) => !e?.periodo ? "" : esBate(d) ? `${e.mitad === "alta" ? "▲" : "▼"} ${e.periodo}` : d === "baloncesto" ? (e.periodo > 4 ? "TE" : `${e.periodo}C`) : `P${e.periodo}`;

// Texto legible sobre cualquier color de equipo.
export const tinta = (hex) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt((hex || "#1f4e9e").slice(i, i + 2), 16) / 255).map((c) => c <= .03928 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4);
  return .2126 * r + .7152 * g + .0722 * b > .35 ? "#11161d" : "#fff";
};

export const diamante = (bases = [], clase = "") => h`<svg class="diamante ${clase}" viewBox="0 0 60 44" role="img" aria-label="Corredores: ${bases.map((b, i) => b != null ? ["primera", "segunda", "tercera"][i] : "").filter(Boolean).join(", ") || "ninguno"}">${[[44, 28], [30, 14], [16, 28]].map(([x, y], i) => h`<rect data-base="${i}" x="${x - 8}" y="${y - 8}" width="16" height="16" rx="1.5" transform="rotate(45 ${x} ${y})" class="${bases[i] != null ? "ocupada" : ""}"/>`)}</svg>`;
