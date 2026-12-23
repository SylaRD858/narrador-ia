import { h, $, $$, pinta, api } from "/web/comun.js";
import { E, hacer, avisar } from "./app.js";

const BUSES = [
  ["aire_salida", "1. Aire", "Voz de la IA hacia OBS", "salidas", "--aire", "aire"],
  ["intercom_salida", "2. Intercom privado", "Solo sus audífonos", "salidas", "--inter", "intercom"],
  ["director_entrada", "3. Micrófono del director", "Se abre con Espacio o los botones de hablar", "entradas", "--inter", "director"],
  ["humano_entrada", "4. Co-narrador o ambiente", "La IA lo escucha y le cede el paso", "entradas", "--humano", "humano"],
  ["retorno_invitado_salida", "Retorno del invitado", "Oye todo menos su propia voz", "salidas", "--humano", "retorno"],
];
let D;
export async function vistaAudio(caja) {
  pinta(caja, h`<p class="suave">Buscando dispositivos…</p>`);
  D = await hacer(() => api("audio")); if (!D) return;
  const p = D.perfiles.find((x) => x.activo) || { nombre: "Principal", ...D.sugerido }, a = { ...D.ajustes, ...JSON.parse(p.ajustes_json || "{}") };
  const sel = ([k, , , campo]) => h`<select name="${k}" aria-label="Dispositivo">${k === "aire_salida" ? h`<option value="obs:directo" ${!p[k] || p[k] === "obs:directo" ? "selected" : ""}>Directo a OBS (recomendado)</option>` : h`<option value="">Ninguno</option>`}${D.dispositivos.filter((d) => d[campo]).map((d) => h`<option value="${d.clave}" ${d.clave === p[k] ? "selected" : ""}>${d.nombre}${d.cable && campo === "salidas" ? " (cable virtual)" : ""}</option>`)}${p[k] && p[k] !== "obs:directo" && !D.dispositivos.some((d) => d.clave === p[k]) ? h`<option value="${p[k]}" selected>${p[k].split(" · ")[0]} (desconectado)</option>` : ""}</select>`;
  const barra = (k, t, min, max, u) => h`<label><span>${t}: <output>${a[k]}</output> ${u}</span><input type="range" name="aj_${k}" min="${min}" max="${max}" value="${a[k]}"></label>`;
  pinta(caja, h`<form class="dos" id="f-audio"><section class="panel"><div class="fila entre"><h2>Buses de audio</h2><label class="lado">Perfil<input name="nombre" value="${p.nombre}" style="width:170px" list="perfiles"></label><datalist id="perfiles">${D.perfiles.map((x) => h`<option>${x.nombre}</option>`)}</datalist></div>
    <div id="errores"></div>
    <div>${BUSES.map((b) => h`<div class="bus"><i style="background:var(${b[4]})"></i><div><b>${b[1]}</b><br><span class="suave chico">${b[2]}</span><div class="vu"><span data-vu="${b[5]}"></span></div></div>${sel(b)}<div class="fila">${["aire", "intercom"].includes(b[5]) ? h`<button type="button" data-tono="${b[5]}">Tono</button><button type="button" data-tono="${b[5]}" data-voz>Voz</button>` : ""}</div></div>`)}</div>
    <div class="fila"><button class="fuerte">Guardar y activar</button><button type="button" id="b-buscar">Buscar de nuevo</button></div>
    ${D.dispositivos.length ? "" : h`<p class="aviso leve">No encontré dispositivos de audio en esta computadora.</p>`}</section>
    <div class="columna"><section class="panel"><h2>Mezcla</h2>${barra("ganancia_ia", "Volumen de la IA al aire", -20, 10, "dB")}${barra("ducking", "Cuánto baja la IA cuando habla el humano", -40, 0, "dB")}${barra("ganancia_intercom", "Volumen del intercom", -20, 10, "dB")}${barra("escucha_aire", "Aire en sus audífonos", -60, 0, "dB")}${barra("margen_voz", "Voz sobre el ruido del estadio", 4, 25, "dB")}<label class="lado"><input type="checkbox" name="aj_eco" ${a.eco ? "checked" : ""}>Quitar del micrófono la voz de la IA que se cuele</label></section>
    <section class="panel"><h2>La voz en OBS</h2><p id="voz-obs"></p><div><button type="button" class="fuerte" id="b-voz">Poner la voz en OBS</button></div><details><summary>Hacerlo a mano</summary><p style="margin-top:8px">En OBS agregue una fuente <b>Navegador</b> con la dirección <b>http://127.0.0.1:${location.port}/overlay/voz</b> y marque <b>Controlar audio mediante OBS</b>.</p></details><p class="suave">El micrófono del co-narrador va en OBS como su propia fuente. No capture en OBS el audio de sus audífonos: por ahí se colaría el intercom.</p></section></div></form>`);
  errores(E.med?.audio);
}
const errores = (a) => pinta($("#errores"), h`${(a?.errores || []).map((e) => h`<p class="aviso ${e.startsWith("Aviso") ? "leve" : ""}" style="margin-bottom:6px">${e.replace(/^(GRAVE|Aviso): /, "")}</p>`)}`);
addEventListener("medidores", () => {
  if (!$("#f-audio")) return;
  const a = E.med.audio;
  $$("[data-vu]").forEach((s) => { const n = a.niveles[s.dataset.vu]; s.style.width = Math.max(0, Math.min(100, (n + 60) / 60 * 100)) + "%"; s.style.background = n > -3 ? "var(--aire)" : s.dataset.vu === "humano" && a.humano ? "var(--humano)" : ""; });
  errores(a);
  pinta($("#voz-obs"), a.directo == null ? h`Está usando un dispositivo de audio en vez de la conexión directa.` : a.directo ? h`<span class="luz si">OBS está recibiendo la voz</span>` : h`<span class="luz ojo">OBS todavía no recibe la voz.</span> ${E.obs?.conectado ? "Toque el botón y queda lista en sus escenas." : "Abra OBS y conéctelo en Ojo y OBS."}`);
});
document.addEventListener("input", (e) => { if (e.target.closest("#f-audio") && e.target.type === "range") e.target.parentElement.querySelector("output").textContent = e.target.value; });
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.dataset.tono) hacer(() => api("audio/probar", "POST", { bus: b.dataset.tono, voz: "voz" in b.dataset }));
  if (b.id === "b-voz") { const r = await hacer(() => api("obs/voz", "POST")); if (r) avisar(r.escenas.length ? "Voz agregada en: " + r.escenas.join(", ") : "La voz ya estaba en sus escenas"); }
  if (b.id === "b-buscar") vistaAudio($("#vista"));
});
document.addEventListener("submit", async (e) => {
  if (e.target.id !== "f-audio") return;
  e.preventDefault();
  const f = e.target, o = { nombre: f.nombre.value, ajustes: {} };
  $$("[name]", f).forEach((i) => { if (i.name.startsWith("aj_")) o.ajustes[i.name.slice(3)] = i.type === "checkbox" ? i.checked : +i.value; else o[i.name] = i.value; });
  const r = await hacer(() => api("audio", "PUT", o));
  if (r) { errores(r); avisar(r.activo ? "Audio activo" : "Guardado, pero el audio no arrancó", r.activo ? "info" : "error"); }
});
