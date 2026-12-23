import { h, $, $$, pinta, api } from "/web/comun.js";
import { E, hacer, avisar } from "./app.js";

const MODOS = {
  obs_ws: ["Directo de OBS (sin monitor)", "Lee la escena por la conexión con OBS. No instala nada. Empiece por aquí."],
  camara_virtual: ["Cámara virtual de OBS", "En OBS: Cámara virtual, Configurar, Tipo de salida “Escena”, y elija su multiview."],
  monitor: ["Monitor físico o virtual", "En OBS: clic derecho en la escena, Proyector de escena, y elija ese monitor."],
  ventana: ["Proyector en ventana", "Solo Windows. La ventana debe quedar a la vista, sin nada encima."],
  archivo: ["Video grabado", "Para ensayar con un juego anterior. Escriba la ruta completa del archivo."],
};
const COLOR = { cam_general: "#55b98a", cam_aire: "#ef7d74", zona_marcador_ocr: "#e9a92b" };
const NOMBRE = { cam_general: "Cámara general", cam_aire: "Cámara al aire", zona_marcador_ocr: "Marcador" };
let D, zonas = [], modo, arrastre, reloj;

export async function vistaOjo(caja) {
  D = await hacer(() => api("ojo")); if (!D) return;
  zonas = D.zonas; modo = D.perfil?.modo || "obs_ws";
  pinta(caja, h`<div class="dos"><section class="panel"><div class="fila entre"><h2>Zonas del multiview</h2><span class="suave chico" id="ojo-dato"></span></div>
    <div id="lienzo"><img alt="" hidden><div class="nada" id="ojo-nada">Guarde el origen de la imagen para ver el multiview aquí.</div><div id="zonas"></div></div>
    <div class="fila"><button data-zona="cam_general">Cámara general</button><button data-zona="cam_aire">Cámara al aire</button><button data-zona="zona_marcador_ocr">Número del marcador</button><span class="suave chico crece">Toque para añadir. Arrastre para mover, la esquina para cambiar el tamaño.</span></div><div id="lista-zonas"></div></section>
    <div class="columna"><form class="panel" id="f-ojo"><h2>De dónde mira la IA</h2><label>Modo<select name="modo">${Object.entries(MODOS).map(([k, m]) => h`<option value="${k}" ${k === modo ? "selected" : ""}>${m[0]}</option>`)}</select></label><div id="origen"></div><div><button class="fuerte">Guardar origen y zonas</button></div></form>
    <section class="panel"><h2>Escenas de OBS</h2><div id="escenas"></div></section></div></div>`);
  origen(); dibujar(); escenas();
  clearInterval(reloj); reloj = setInterval(foto, 700); foto();
}
function origen() {
  const o = D.perfil?.modo === modo ? D.perfil.origen : "", esc = D.obs.escenas.map((x) => x.nombre);
  const campo = modo === "obs_ws" ? h`<label>Escena del multiview${esc.length ? h`<select name="origen">${[...new Set([o, ...esc])].filter(Boolean).map((e) => h`<option ${e === o ? "selected" : ""}>${e}</option>`)}</select>` : h`<input name="origen" value="${o}" placeholder="Nombre exacto de la escena">`}</label>`
    : modo === "monitor" ? h`<label>Monitor<select name="origen">${D.monitores.map((m) => h`<option value="${m.n}" ${String(m.n) === o ? "selected" : ""}>Monitor ${m.n}, ${m.ancho}×${m.alto}</option>`)}</select></label>`
    : modo === "camara_virtual" ? h`<label>Número de cámara<input name="origen" type="number" min="0" max="20" value="${o || 0}"><span class="chico">Pruebe 0, 1, 2… hasta ver el multiview</span></label>`
    : h`<label>${modo === "archivo" ? "Ruta del video" : "Título de la ventana (vacío: busca el proyector)"}<input name="origen" value="${o}"></label>`;
  const abre = modo === "monitor" || modo === "ventana";
  pinta($("#origen"), h`<div class="columna"><p class="suave">${MODOS[modo][1]}</p>${campo}${abre && D.obs.conectado ? h`<div class="fila"><select id="pr-escena" class="crece" aria-label="Escena">${esc.map((e) => h`<option>${e}</option>`)}</select>${modo === "monitor" ? h`<select id="pr-monitor" class="crece" aria-label="Monitor de OBS">${D.monitores_obs.map((m) => h`<option value="${m.monitorIndex}">${m.monitorName}</option>`)}</select>` : ""}<button type="button" id="b-proyectar">Proyectar desde aquí</button></div>` : ""}${modo === "monitor" ? h`<p class="suave chico">¿Sin monitor extra? El instalador puede agregar un monitor virtual gratis y OBS lo verá como uno más.</p>` : ""}</div>`);
}
function escenas() {
  const o = E.obs || D.obs, P = { juego: "Juego", comercial: "Comercial", grafico: "Gráficos o info", pausa: "Pausa" };
  pinta($("#escenas"), !o.conectado ? h`<p class="suave">${o.error || "Conectando…"}. En OBS abra Herramientas, Ajustes del servidor WebSocket, y marque Activar. Con “Mostrar información de conexión” copie la contraseña y péguela aquí.</p><form id="f-obs" class="fila" style="margin-top:10px"><input type="password" name="clave" class="crece" autocomplete="off" required placeholder="Contraseña de OBS" aria-label="Contraseña de OBS"><button class="fuerte">Conectar</button></form>` : h`<p class="suave chico" style="margin-bottom:8px">Diga qué ve el público en cada una. En comercial o pausa la IA calla y sigue vigilando la cámara general.</p><table>${o.escenas.map((e) => h`<tr><td>${e.nombre}${e.nombre === o.escena ? h` <span class="sale">al aire</span>` : ""}</td><td><select data-escena="${e.nombre}" aria-label="Papel de ${e.nombre}">${Object.entries(P).map(([k, n]) => h`<option value="${k}" ${k === e.papel ? "selected" : ""}>${n}</option>`)}</select></td></tr>`)}</table><div class="fila" style="margin-top:12px"><button id="b-graficos">Agregar marcador y apuntes a “${o.escena}”</button><button id="b-voz">Poner la voz en OBS</button></div>`);
}
function dibujar() {
  pinta($("#zonas"), h`${zonas.map((z, i) => h`<div class="zona" data-i="${i}" style="--c:${COLOR[z.nombre]};left:${z.x * 100}%;top:${z.y * 100}%;width:${z.w * 100}%;height:${z.h * 100}%"><span>${NOMBRE[z.nombre]}${z.campo ? ": " + z.campo : ""}</span><i></i></div>`)}`);
  const CAMPOS = { "puntos.v": "Puntos del visitante", "puntos.l": "Puntos del local", periodo: "Entrada o cuarto", outs: "Outs", bolas: "Bolas", strikes: "Strikes" };
  pinta($("#lista-zonas"), h`<ul class="lista">${zonas.map((z, i) => h`<li><i class="muestra" style="background:${COLOR[z.nombre]}"></i><span class="crece">${NOMBRE[z.nombre]}</span>${z.nombre === "zona_marcador_ocr" ? h`<select data-campo="${i}" style="width:auto" aria-label="Qué número es">${Object.entries(CAMPOS).map(([k, n]) => h`<option value="${k}" ${k === z.campo ? "selected" : ""}>${n}</option>`)}</select>` : ""}<button class="liso" data-borra="${i}">Quitar</button></li>`)}</ul>`);
}
async function foto() {
  const img = $("#lienzo img"); if (!img) return clearInterval(reloj);
  const m = E.med?.ojo;
  $("#ojo-nada").hidden = !!m?.imagen && !m.error;
  if (m?.error) $("#ojo-nada").textContent = m.error;
  $("#ojo-dato").textContent = m?.imagen ? `${m.fps} fotos/s, movimiento ${m.movimiento.cam_general ?? 0}${m.ocr_error ? ", " + m.ocr_error : ""}` : "";
  if (!m?.imagen || document.hidden) return;
  const n = new Image(); n.onload = () => { img.src = n.src; img.hidden = false; }; n.src = "/api/ojo/cuadro.jpg?" + Date.now();
}
document.addEventListener("pointerdown", (e) => {
  const z = e.target.closest(".zona"); if (!z) return;
  e.preventDefault(); const c = $("#lienzo").getBoundingClientRect();
  arrastre = { i: +z.dataset.i, talla: e.target.tagName === "I", x: e.clientX, y: e.clientY, c, o: { ...zonas[+z.dataset.i] } };
});
addEventListener("pointermove", (e) => {
  if (!arrastre) return;
  const a = arrastre, dx = (e.clientX - a.x) / a.c.width, dy = (e.clientY - a.y) / a.c.height, z = zonas[a.i], lim = (v, m, M) => Math.min(M, Math.max(m, v));
  if (a.talla) { z.w = lim(a.o.w + dx, .015, 1 - z.x); z.h = lim(a.o.h + dy, .015, 1 - z.y); } else { z.x = lim(a.o.x + dx, 0, 1 - z.w); z.y = lim(a.o.y + dy, 0, 1 - z.h); }
  dibujar();
});
addEventListener("pointerup", () => { arrastre = null; });
document.addEventListener("change", (e) => {
  const t = e.target;
  if (t.closest("#f-ojo") && t.name === "modo") { modo = t.value; origen(); }
  if (t.dataset.campo) { zonas[+t.dataset.campo].campo = t.value; dibujar(); }
  if (t.dataset.escena) hacer(async () => { E.obs = await api("obs/escenas", "PUT", { [t.dataset.escena]: t.value }); }, "Escena guardada");
});
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.dataset.zona) {
    const n = b.dataset.zona;
    if (n !== "zona_marcador_ocr" && zonas.some((z) => z.nombre === n)) return avisar("Esa zona ya está. Arrástrela a su lugar.");
    zonas.push(n === "zona_marcador_ocr" ? { nombre: n, campo: "puntos.v", x: .45, y: .45, w: .08, h: .1 } : { nombre: n, campo: null, x: n === "cam_aire" ? .5 : 0, y: 0, w: .5, h: .5 }); dibujar();
  }
  if (b.dataset.borra) { zonas.splice(+b.dataset.borra, 1); dibujar(); }
  if (b.id === "b-proyectar") hacer(() => api("obs/proyector", "POST", { escena: $("#pr-escena").value, monitor: $("#pr-monitor") ? +$("#pr-monitor").value : null }), "Proyector abierto en OBS");
  if (b.id === "b-graficos") { const r = await hacer(() => api("obs/graficos", "POST", { escena: (E.obs || D.obs).escena })); if (r) avisar(r.hechos.join(". ")); }
});
document.addEventListener("submit", async (e) => {
  if (e.target.id === "f-obs") { e.preventDefault(); if (await hacer(() => api("obs/clave", "PUT", { clave: e.target.clave.value }), "Conectando con OBS…")) { e.target.reset(); setTimeout(() => $("#escenas") && escenas(), 4500); } return; }
  if (e.target.id !== "f-ojo") return;
  e.preventDefault();
  if (await hacer(() => api("ojo", "PUT", { modo, origen: e.target.origen?.value || "", zonas }), "Ojo guardado")) D.perfil = { modo, origen: e.target.origen?.value || "" };
});
