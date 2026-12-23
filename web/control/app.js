import { h, $, $$, pinta, api, enlace, esBate, diamante } from "/web/comun.js";
import { vistaAudio } from "./audio.js";
import { vistaVoz } from "./voz.js";
import { vistaOjo } from "./ojo.js";
import { vistaDatos, vistaReglas } from "./datos.js";
import { vistaCalendario } from "./calendario.js";
import { vistaAsistente } from "./asistente.js";
import { vistaUsuarios, vistaCuenta } from "./usuarios.js";

export const E = { juego: null, dir: null, cola: null, obs: null, med: null, ajustes: {}, ayuda: {}, entorno: {}, bitacora: [], rechazos: [], conectado: false, web: false, yo: null };
let seccion = "vivo", elegido = "", ladoB = "v", ws, atrasCmd = [], posCmd = -1;

export function avisar(texto, nivel = "info") {
  const p = document.createElement("p");
  p.className = nivel; p.textContent = texto;
  $("#avisos").append(p);
  while ($("#avisos").children.length > 4) $("#avisos").firstChild.remove();
  setTimeout(() => p.remove(), nivel === "info" ? 4000 : 8000);
}
// Ejecuta una acción y muestra el error donde se ve.
export async function hacer(f, exito) {
  try { const r = await f(); if (exito) avisar(exito); return r ?? true; }
  catch (e) { if (e.codigo === 401) return entrada(); avisar(e.message, "error"); return null; }
}
const anotar = (clase, texto) => { E.bitacora = [{ clase, texto }, ...E.bitacora].slice(0, 60); };
async function orden(texto) {
  const r = await hacer(() => api("comando", "POST", { texto }));
  if (r) { anotar("inter", r.respuesta); refrescar(); }
  return r;
}

/* ───────── En vivo ───────── */
const FUENTES = { ocr: "leído del marcador", vision: "del ojo", voz: "por voz", correccion: "corregida", humano: "del compañero" };
const GRANDES = ["hr", "k", "clave", "p3", "dp"];
function vistaVivo(caja) {
  const g = E.juego, d = E.dir || {};
  if (!g) return pinta(caja, h`<section class="panel" style="max-width:560px"><h2>No hay un juego en pantalla</h2><p class="suave">Vaya a Ligas y juegos, elija un juego y toque Transmitir.</p><div><button class="fuerte" data-ir="datos">Ir a Ligas y juegos</button></div></section>`);
  if (!$(".vivo", caja)) pinta(caja, h`<div class="vivo"><div class="columna"><section class="panel" id="p-marcador"></section><section class="panel" id="p-jugadas"></section></div>
    <div class="columna"><section class="panel" id="p-voz"></section><section class="panel"><form id="f-orden" class="fila"><input id="orden" class="crece" autocomplete="off" list="comandos" placeholder="Escriba una orden: jonrón de Pérez, /luego corte …" aria-label="Orden"><button class="fuerte">Enviar</button></form><datalist id="comandos">${Object.entries(E.ayuda).map(([c, a]) => h`<option value="${c} ">${a}</option>`)}</datalist><div class="bitacora" id="p-bitacora"></div></section><section class="panel" id="p-eventos"></section></div>
    <div class="columna"><section class="panel"><div class="ptt"><button class="inter" data-ptt="director">Intercom<small>privado, tecla Espacio</small></button><button class="aire" data-ptt="aire">Hablar al aire<small>lo oye el público</small></button></div></section><section class="panel" id="p-ojo" hidden></section><section class="panel" id="p-luego"></section><section class="panel" id="p-apuntes"></section></div></div>`);
  const e = g.estado, bate = esBate(g.deporte);
  const bolitas = (campo, n, tot, clase = "") => h`<div class="bolitas">${Array.from({ length: tot }, (_, i) => h`<button data-fijar="${campo}" data-valor="${n === i + 1 ? i : i + 1}" class="${n > i ? "si " + clase : ""}" aria-label="${campo}: ${i + 1}"></button>`)}</div>`;
  pinta($("#p-marcador"), h`${["v", "l"].map((l) => h`<div class="equipo"><i style="background:${g[l].color}"></i><b>${g[l].nombre}</b><div class="puntos"><button data-puntos="${l}" data-dif="-1" aria-label="Quitar punto a ${g[l].nombre}">−</button><output>${e.puntos[l]}</output><button data-puntos="${l}" data-dif="1" aria-label="Sumar punto a ${g[l].nombre}">+</button></div></div>`)}
    ${bate ? h`<div class="situacion">${diamante(e.bases)}<div class="cuenta"><span>Bolas</span>${bolitas("bolas", e.bolas, 3)}<span>Strikes</span>${bolitas("strikes", e.strikes, 2)}<span>Outs</span>${bolitas("outs", e.outs, 2, "out")}</div></div>` : ""}
    <p>${g.situacion}</p>
    ${bate ? h`<div class="par"><label>Al bate<select id="s-bat">${opciones("bate", g.bateador?.id)}</select></label><label>Lanzando<select id="s-lan"><option value="">Sin definir</option>${opciones("lanza", g.lanzador?.id)}</select></label></div>` : ""}
    <div class="fila">${g.estado_juego === "programado" ? h`<button class="fuerte" data-cmd="/inicio">Empezar transmisión</button>` : ""}${g.estado_juego === "final" ? h`<span class="suave">Juego cerrado</span><button data-reabrir="${g.id}">Reabrir</button>` : h`<button data-cmd="/deshacer">Deshacer</button><button data-final>Terminar juego</button>`}</div>`);
  const jug = d.jugadas || {};
  pinta($("#p-jugadas"), h`${bate ? "" : h`<div class="modos" role="group" aria-label="Equipo">${["v", "l"].map((l) => h`<button data-lado="${l}" aria-pressed="${ladoB === l}">${g[l].nombre}</button>`)}</div>`}
    <label>${bate ? "Jugador distinto al del turno (robo, cambio de lanzador)" : "Jugador"}<select id="s-jug"><option value="">${bate ? "El que está al bate" : "Solo el equipo"}</option>${(bate ? ["v", "l"] : [ladoB]).map((l) => (d.alineacion?.[l] || []).map((j) => h`<option value="${j.jugador_id}" ${String(j.jugador_id) === elegido ? "selected" : ""}>${j.numero ? "#" + j.numero + " " : ""}${j.nombre}${bate ? " (" + g[l].abr + ")" : ""}</option>`))}</select></label>
    <div class="jugadas">${Object.entries(jug).map(([k, n]) => h`<button data-jugada="${k}" class="${GRANDES.includes(k) ? "grande" : ""}" ${g.estado_juego === "final" ? "disabled" : ""}>${n}</button>`)}</div>`);
  vozEnVivo();
  pinta($("#p-bitacora"), E.bitacora.length ? h`${E.bitacora.map((b) => h`<p class="${b.clase}">${b.texto}</p>`)}` : h`<p class="suave">Aquí verá las respuestas privadas y lo que la IA oye.</p>`);
  pinta($("#p-eventos"), h`<h2>Últimas jugadas</h2>${d.eventos?.length ? h`<ul class="lista">${d.eventos.slice(0, 7).map((x) => h`<li><span class="crece">${x.nombre}${x.jugador ? " de " + x.jugador : ""}</span><span class="suave chico">${FUENTES[x.fuente] || ""} ${bate ? (x.mitad === "alta" ? "▲" : "▼") + x.periodo : x.periodo}</span></li>`)}</ul>` : h`<p class="suave">Todavía nada.</p>`}`);
  const pr = d.propuestas || [];
  $("#p-ojo").hidden = !pr.length;
  pinta($("#p-ojo"), h`<h2>El ojo vio algo</h2>${pr.map((p) => h`<div class="propuesta"><b>${p.nombre}, ${Math.round(p.confianza * 100)}% seguro</b><span>${p.descripcion}</span>${p.fuera ? h`<span class="sale">El público no lo está viendo</span>` : ""}<div class="fila"><button class="fuerte" data-cmd="/confirmar ${p.id}">Confirmar</button><button data-cmd="/descartar ${p.id}">Descartar</button></div></div>`)}`);
  const CUANDO = { corte: "Próximo corte", entrada: bate ? "Cambio de entrada" : "Cambio de cuarto", pausa: "En la pausa", regreso: "Al volver" };
  pinta($("#p-luego"), h`<h2>Para decir luego</h2><form id="f-luego" class="fila"><select name="cuando" aria-label="Cuándo">${Object.entries(CUANDO).map(([k, n]) => h`<option value="${k}">${n}</option>`)}</select><input name="texto" class="crece" required placeholder="Qué debe decir" aria-label="Qué debe decir"><button>Añadir</button></form>
    ${d.directrices?.length ? h`<ul class="lista">${d.directrices.map((x) => h`<li><span class="crece">${x.texto}<br><small class="suave">${CUANDO[x.disparador]}</small></span><button class="liso" data-quitar-dir="${x.id}">Quitar</button></li>`)}</ul>` : ""}
    <div class="fila"><button data-cmd="/anuncio">Leer comercial</button><button data-cmd="/chiste">Chiste</button></div>`);
  pinta($("#p-apuntes"), h`<h2>Apuntes para pantalla</h2><form id="f-nota" class="fila"><input name="texto" class="crece" required placeholder="Dato, récord, nota" aria-label="Apunte"><button>Guardar</button></form><ul class="lista">${(d.apuntes || []).slice(0, 12).map((a) => h`<li><span class="crece">${a.texto}</span>${a.estado === "al_aire" ? h`<button data-apunte="${a.id}" data-estado="listo"><span class="sale">Bajar</span></button>` : h`<button data-apunte="${a.id}" data-estado="al_aire">Mostrar</button>`}<button class="liso" data-apunte="${a.id}" data-estado="archivado" aria-label="Archivar">×</button></li>`)}</ul>`);
}
function opciones(que, id) {
  const g = E.juego, at = g.estado.mitad === "alta" ? "v" : "l", l = que === "bate" ? at : at === "v" ? "l" : "v";
  return (E.dir?.alineacion?.[l] || []).filter((j) => que !== "bate" || j.orden).map((j) => h`<option value="${j.jugador_id}" ${j.jugador_id === id ? "selected" : ""}>${que === "bate" ? j.orden + ". " : ""}${j.nombre}</option>`);
}
function vozEnVivo() {
  const c = E.cola; if (!c || !$("#p-voz")) return;
  const TIPO = { jugada: "jugada", comentario: "comentario", turno: "presentación", relleno: "conversación", comercial: "comercial", saludo: "saludo", directo: "orden directa", regla: "reglamento", directriz: "encargo", transicion: "transición", respuesta: "respuesta", conteo: "conteo", correccion: "corrección" };
  pinta($("#p-voz"), h`<div class="modos" role="group" aria-label="Quién lleva la narración">${[["ia", "IA principal"], ["compartido", "Compartido"], ["humano", "Humano principal"]].map(([k, n]) => h`<button data-cmd="/turno ${k}" aria-pressed="${c.modo === k}">${n}</button>`)}</div>
    <div class="alaire ${c.actual ? "on" : ""}">${c.actual ? h`<p>${c.actual.texto}</p><small>${TIPO[c.actual.tipo]}${c.actual.origen === "ia" ? ", redactado por la IA" : ""}</small>` : h`<p class="suave">${c.pausado ? "Narración en pausa" : "En silencio"}</p>`}</div>
    <div class="fila">${c.pausado ? h`<button class="fuerte" data-cmd="/sigue">Reanudar</button>` : h`<button data-cmd="/pausa">Pausar IA</button>`}<button data-cmd="/callar" ${c.actual ? "" : "disabled"}>Cortar frase</button></div>
    ${c.cola.length ? h`<ul class="lista">${c.cola.map((i) => h`<li><span class="crece">${i.texto}</span><button class="liso" data-quitar="${i.id}">Quitar</button></li>`)}</ul>` : ""}`);
}

/* ───────── Ajustes ───────── */
function vistaAjustes(caja) {
  const a = E.ajustes, num = (k, t, ayuda, min, max, paso = 1) => h`<label>${t}<input type="number" name="${k}" value="${a[k]}" min="${min}" max="${max}" step="${paso}">${ayuda ? h`<span class="chico">${ayuda}</span>` : ""}</label>`, si = (k, t) => h`<label class="lado"><input type="checkbox" name="${k}" ${a[k] ? "checked" : ""}>${t}</label>`;
  pinta(caja, h`<div class="dos"><form class="panel" id="f-ajustes"><h2>Narración</h2><div class="par"><label>Nombre de la IA<input name="nombre_ia" value="${a.nombre_ia}"></label><label>Nombre del co-narrador<input name="nombre_humano" value="${a.nombre_humano}"></label>
    ${num("silencio_max", "Silencio máximo (segundos)", "Después, la IA retoma la palabra", 4, 120)}${num("pausa_humano", "Espera tras el humano (segundos)", "Antes de que la IA hable", 0.3, 5, 0.1)}${num("enfriamiento_remate", "Descanso entre chistes (segundos)", "Por tipo de jugada", 0, 1800)}</div>${si("chistes", "Permitir chistes y remates")}${si("responder_humano", "Responder cuando el co-narrador le habla")}
    <h2>Ojo</h2><div class="par">${num("fps_base", "Fotos por segundo en reposo", "", 0.2, 10, 0.1)}${num("fps_rafaga", "Fotos por segundo con acción", "", 1, 20)}${num("sensibilidad", "Sensibilidad al movimiento", "Menor número, más sensible", 1, 12, 0.5)}${num("vision_confianza", "Seguridad mínima (0 a 1)", "Solo si anota sin confirmar", 0.5, 1, 0.05)}</div>${si("ocr_activo", "Leer el marcador de la imagen")}${si("vision_auto", "Anotar jugadas del ojo sin confirmar (puede equivocarse al aire)")}<div><button class="fuerte">Guardar</button></div></form>
    <div class="columna"><section class="panel"><h2>Sistema</h2><table><tr><td>IA</td><td>${E.entorno.ia ? E.entorno.modelo : "Sin configurar: usa frases incluidas"}</td></tr><tr><td>Usos de hoy</td><td>${E.med ? `${E.med.ia.usos.texto} de texto, ${E.med.ia.usos.vision} de imagen` : ""} ${E.med?.ia.error ? "(último error: " + E.med.ia.error + ")" : ""}</td></tr><tr><td>Voz</td><td>${E.entorno.voz}</td></tr><tr><td>Página en internet</td><td>${!E.entorno.enlace ? h`Sin conectar <button class="liso" id="b-salir">Entrar con mi cuenta</button>` : h`<a href="${E.entorno.enlace.url}" target="_blank">${E.entorno.enlace.url}</a><br>${E.entorno.enlace.error || "Al día"}${E.entorno.enlace.pendientes ? `, ${E.entorno.enlace.pendientes} juegos por subir` : ""}`}</td></tr><tr><td>Transcripción</td><td>${E.entorno.transcripcion ? "Instalada" : "No instalada"}</td></tr></table><div><button id="b-salir">Cerrar sesión</button></div><p class="suave chico">La clave de la IA, la voz y la contraseña de OBS se cambian repitiendo el asistente de instalación.</p></section>
    <section class="panel"><h2>Ensayar al co-narrador</h2><p class="suave chico">Escriba lo que diría su compañero. La IA lo trata como si lo hubiera oído.</p><form id="f-humano" class="fila"><input name="texto" class="crece" required placeholder="No, compadre, van dos outs" aria-label="Frase"><button>Decir</button></form></section>
    <section class="panel"><h2>Frases que no salieron</h2><p class="suave chico">El verificador las detuvo por traer datos sin respaldo.</p>${E.rechazos.length ? h`<ul class="lista">${E.rechazos.map((r) => h`<li><span>${r.texto}<br><small class="sale">${r.motivo}</small></span></li>`)}</ul>` : h`<p class="suave">Ninguna.</p>`}</section></div></div>`);
}

/* ───────── armazón ───────── */
let SECCIONES = { vivo: ["En vivo", vistaVivo], datos: ["Ligas y juegos", vistaDatos], calendario: ["Calendario", vistaCalendario], reglas: ["Reglamentos", vistaReglas], voz: ["Voz", vistaVoz], audio: ["Audio", vistaAudio], ojo: ["Ojo y OBS", vistaOjo], ajustes: ["Ajustes", vistaAjustes] };
const WEB = { datos: SECCIONES.datos, calendario: SECCIONES.calendario, reglas: SECCIONES.reglas, usuarios: ["Usuarios", vistaUsuarios], cuenta: ["Mi cuenta", vistaCuenta] };
const OCULTAS = { asistente: vistaAsistente };
export function ir(s) { seccion = s; $("#vista").innerHTML = ""; $("#vista")._html = null; barra(); (OCULTAS[s] || SECCIONES[s][1])($("#vista"), true); }
function barra() {
  const g = E.juego, o = E.obs, au = E.med?.audio, PAPEL = { juego: "juego", comercial: "comercial", grafico: "gráfico", pausa: "pausa" };
  pinta($("#titulo"), h`${E.web ? "Panel de ligas" : g ? `${g.v.abr} ${g.estado.puntos.v}, ${g.l.abr} ${g.estado.puntos.l}` : "Narrador IA"}`);
  pinta($("#menu"), h`${Object.entries(SECCIONES).map(([k, [n]]) => h`<button data-ir="${k}" ${k === seccion || (k === "datos" && OCULTAS[seccion]) ? h`aria-current="page"` : ""}>${n}</button>`)}`);
  if (E.web) return pinta($("#luces"), h`<a href="/" target="_blank">Ver página</a><span>${E.yo?.nombre}</span><button class="liso" id="b-salir">Salir</button>`);
  pinta($("#luces"), h`${E.conectado ? "" : h`<span class="luz no">Sin conexión</span>`}<span class="luz ${o?.conectado ? (o.papel === "juego" ? "si" : "ojo") : ""}" title="${o?.error}">${o?.conectado ? "Al aire: " + PAPEL[o.papel] : "OBS apagado"}</span><span class="luz ${au?.activo ? "si" : ""}">Audio</span><span class="luz ${E.med?.ojo.imagen && !E.med.ojo.error ? "si" : ""}">Ojo</span>`);
}
let pendiente;
function refrescar() { cancelAnimationFrame(pendiente); pendiente = requestAnimationFrame(() => { barra(); if (seccion === "vivo") { const a = document.activeElement; if (a?.tagName === "SELECT" && a.closest("#p-marcador,#p-jugadas,#p-luego")) return vozEnVivo(); if (a?.closest?.("#f-luego,#f-nota") && a.value) return vozEnVivo(); const foco = a?.name && a.closest("#f-luego,#f-nota") && [a.form.id, a.name]; vistaVivo($("#vista")); if (foco) $(`#${foco[0]} [name=${foco[1]}]`)?.focus(); } }); }

document.addEventListener("click", async (ev) => {
  const b = ev.target.closest("button, rect[data-base]"); if (!b) return;
  const d = b.dataset, e = E.juego?.estado;
  if (b.id === "b-salir") { await hacer(() => api("salir", "POST")); location.reload(); }
  else if (d.ir) ir(d.ir);
  else if (d.cmd) orden(d.cmd);
  else if (d.jugada) { const j = $("#s-jug").value; const bate = esBate(E.juego.deporte); b.disabled = true; await hacer(() => api("evento", "POST", { tipo: d.jugada, jugador_id: +j || null, lado: bate ? null : ladoB })); b.disabled = false; elegido = ""; refrescar(); }
  else if (d.puntos) hacer(() => api("marcador", "POST", { ["puntos." + d.puntos]: Math.max(0, e.puntos[d.puntos] + +d.dif) }));
  else if (d.fijar) hacer(() => api("marcador", "POST", { [d.fijar]: +d.valor }));
  else if (d.base) { const bases = [...e.bases]; bases[+d.base] = bases[+d.base] == null ? true : null; hacer(() => api("marcador", "POST", { bases })); }
  else if (d.lado) { ladoB = d.lado; elegido = ""; refrescar(); }
  else if (d.quitar) hacer(() => api("cola/" + d.quitar, "DELETE"));
  else if (d.quitarDir) hacer(() => api("directrices/" + d.quitarDir, "DELETE"));
  else if (d.apunte) hacer(() => api("apuntes/" + d.apunte, "PUT", { estado: d.estado }));
  else if (d.reabrir) hacer(() => api(`juegos/${d.reabrir}/reabrir`, "POST"));
  else if ("final" in d) { if (confirm(`¿Terminar el juego ${E.juego.v.abr} ${e.puntos.v}, ${E.juego.l.abr} ${e.puntos.l}? La IA despedirá la transmisión.`)) orden("/final"); }
});
document.addEventListener("change", (ev) => {
  const t = ev.target;
  if (t.id === "s-jug") elegido = t.value;
  if (t.id === "s-bat") { hacer(() => api("marcador", "POST", { bateador: +t.value })); t.blur(); }
  if (t.id === "s-lan" && t.value) { hacer(() => api("marcador", "POST", { lanzador: +t.value })); t.blur(); }
});
document.addEventListener("submit", async (ev) => {
  const f = ev.target, dat = Object.fromEntries(new FormData(f));
  if (f.id === "f-orden") { ev.preventDefault(); const i = $("#orden"), x = i.value.trim(); if (!x) return; if (await orden(x)) { atrasCmd = [x, ...atrasCmd].slice(0, 30); posCmd = -1; i.value = ""; } }
  if (f.id === "f-luego") { ev.preventDefault(); f.texto.value = ""; orden(`/luego ${dat.cuando} ${dat.texto}`); }
  if (f.id === "f-nota") { ev.preventDefault(); f.texto.value = ""; orden("/nota " + dat.texto); }
  if (f.id === "f-humano") { ev.preventDefault(); if (await hacer(() => api("humano", "POST", { texto: dat.texto }), "Dicho")) f.reset(); }
  if (f.id === "f-ajustes") { ev.preventDefault(); const o = {}; $$("[name]", f).forEach((i) => o[i.name] = i.type === "checkbox" ? i.checked : i.type === "number" ? +i.value : i.value); const r = await hacer(() => api("ajustes", "PUT", o), "Ajustes guardados"); if (r) E.ajustes = r; }
});

/* PTT: mantener presionado (ratón, dedo o Espacio) */
let abierto = null;
function ptt(destino, abre) {
  if (abre ? abierto : !abierto) return;
  if (abre && !E.med?.audio.activo) return avisar("El audio está apagado. Actívelo en la sección Audio.", "error");
  abierto = abre ? destino : null;
  ws.enviar({ t: "ptt", destino, abre });
  $$("[data-ptt]").forEach((b) => b.classList.toggle("on", b.dataset.ptt === abierto));
}
document.addEventListener("pointerdown", (e) => { const b = e.target.closest("[data-ptt]"); if (b) { e.preventDefault(); ptt(b.dataset.ptt, true); } });
for (const x of ["pointerup", "pointercancel", "blur"]) addEventListener(x, () => ptt(null, false));
const escribiendo = (t) => t.closest?.("input, select, textarea, dialog");
addEventListener("keydown", (e) => {
  if (e.code === "Space" && !e.repeat && !escribiendo(e.target)) { e.preventDefault(); e.target.blur?.(); ptt("director", true); }
  else if (e.code === "Space" && !escribiendo(e.target)) e.preventDefault();
  if (e.key === "/" && !escribiendo(e.target) && $("#orden")) { e.preventDefault(); $("#orden").focus(); $("#orden").value = "/"; }
  if (e.target.id === "orden" && ["ArrowUp", "ArrowDown"].includes(e.key) && atrasCmd.length && (posCmd >= 0 || !e.target.value)) { e.preventDefault(); posCmd = Math.max(-1, Math.min(atrasCmd.length - 1, posCmd + (e.key === "ArrowUp" ? 1 : -1))); e.target.value = atrasCmd[posCmd] || ""; }
});
addEventListener("keyup", (e) => { if (e.code === "Space") ptt(null, false); });

function entrada() {
  if (E.web) return entradaWeb();
  $("#menu").innerHTML = ""; $("#menu")._html = null;
  pinta($("#vista"), h`<div class="entrada columna"><form class="panel" id="f-entrar"><h2>Entrar</h2><p class="suave">Con la misma cuenta de su página de ligas.</p><label>Usuario<input name="usuario" autocomplete="username" autocapitalize="none" required autofocus></label><label>Contraseña<input name="clave" type="password" autocomplete="current-password" required></label><button class="fuerte">Entrar</button></form>
    <details class="panel"><summary>Entrar con el PIN, sin internet</summary><form id="f-pin" class="hoja" style="margin-top:12px"><label>PIN<input name="pin" inputmode="numeric" autocomplete="off" required></label><p class="suave chico">Está en la ventana negra del programa.</p><button>Entrar</button></form></details></div>`);
  const enviar = (f, datos) => { f.onsubmit = async (ev) => { ev.preventDefault(); ev.stopPropagation(); const b = $("button", f); b.disabled = true; try { await api("entrar", "POST", datos(f)); arrancar(); } catch (e) { avisar(e.message, "error"); b.disabled = false; } }; };
  enviar($("#f-entrar"), (f) => ({ usuario: f.usuario.value, clave: f.clave.value }));
  enviar($("#f-pin"), (f) => ({ pin: f.pin.value.trim() }));
  return null;
}
// Primera vez que esta PC entra con la cuenta: qué hacer con las ligas que ya tenía.
async function primeraConexion(d) {
  const ir2 = async (accion) => { pinta($("#vista"), h`<section class="panel entrada"><h2>Conectando…</h2><p class="suave">Un momento, estoy trayendo sus ligas.</p></section>`); const r = await hacer(() => api("enlazar", "POST", { accion })); if (r) { avisar("Listo, esta PC quedó conectada"); arrancar(); } else primeraConexion(d); };
  if (!d.aqui.length) { if (d.intento) return pinta($("#vista"), h`<section class="panel entrada"><h2>No se pudo conectar</h2><div><button class="fuerte" id="pc-otra">Intentar de nuevo</button></div></section>`), $("#pc-otra").onclick = () => { d.intento = 0; primeraConexion(d); }; d.intento = 1; return ir2("bajar"); }
  pinta($("#vista"), h`<section class="panel entrada" style="max-width:520px"><h2>Esta PC ya tiene ligas</h2><p>${d.aqui.join(", ")}</p>${d.alla ? h`<p class="suave">Su cuenta ya tiene ${d.alla === 1 ? "una liga" : d.alla + " ligas"} en el servidor. Esta PC usará esas, y lo de aquí se guarda en una copia.</p><div><button class="fuerte" data-pc="bajar">Continuar</button></div>` : h`<p class="suave">Su cuenta todavía no tiene ninguna. Si las sube, se verán en la página pública.</p><div class="fila"><button class="fuerte" data-pc="subir">Subirlas</button><button data-pc="bajar">Empezar vacío</button></div><p class="suave chico">Al empezar vacío, lo de aquí se guarda en una copia.</p>`}</section>`);
  $$("[data-pc]").forEach((b) => { b.onclick = () => ir2(b.dataset.pc); });
}
function entradaWeb() {
  $("#menu").innerHTML = ""; $("#menu")._html = null; $("#luces").innerHTML = ""; $("#luces")._html = null;
  pinta($("#titulo"), h`Panel de ligas`);
  pinta($("#vista"), h`<form class="panel entrada" id="f-entrar"><h2>Entrar</h2><label>Usuario<input name="usuario" autocomplete="username" autocapitalize="none" required autofocus></label><label>Contraseña<input name="clave" type="password" autocomplete="current-password" required></label><button class="fuerte">Entrar</button><a href="/">Volver a la página</a></form>`);
  $("#f-entrar").onsubmit = async (ev) => { ev.preventDefault(); ev.stopPropagation(); try { await api("entrar", "POST", Object.fromEntries(new FormData(ev.target))); arrancar(); } catch (e) { avisar(e.message, "error"); } };
  return null;
}
function recibir(t, d) {
  if (t === "juego") E.juego = d;
  else if (t === "direccion") E.dir = d;
  else if (t === "obs") E.obs = d;
  else if (t === "medidores") { E.med = d; dispatchEvent(new CustomEvent("medidores")); return barra(); }
  else if (t === "cola") { E.cola = d; return seccion === "vivo" && vozEnVivo(); }
  else if (t === "aviso") return avisar(d.texto, d.nivel);
  else if (t === "intercom") anotar("inter", d.texto);
  else if (t === "oido") anotar(d.quien === "humano" ? "humano" : "", (d.quien === "humano" ? "Compañero: " : "Usted: ") + d.texto);
  else if (t === "rechazo") { E.rechazos = [d, ...E.rechazos].slice(0, 20); return; }
  else if (t === "directrices") return api("control").then((c) => { E.dir = c.direccion; refrescar(); });
  refrescar();
}
async function arrancar() {
  let c;
  try { c = await api("acceso"); } catch (e) { avisar(e.message, "error"); return setTimeout(arrancar, 2000); }
  E.web = c.modo === "web"; E.yo = c.usuario;
  if (!E.yo) return entrada();
  if (c.decidir) return primeraConexion(c.decidir);
  if (E.web) { SECCIONES = { ...WEB }; if (!E.yo.dueno) delete SECCIONES.usuarios; document.title = "Panel de ligas"; return ir("datos"); }
  try { c = await api("control"); } catch (e) { return e.codigo === 401 ? entrada() : (avisar(e.message, "error"), setTimeout(arrancar, 2000)); }
  Object.assign(E, { juego: c.juego, dir: c.direccion, cola: c.cola, obs: c.obs, ajustes: c.ajustes, ayuda: c.ayuda, entorno: c.entorno, rechazos: c.rechazos });
  ir("vivo");
  let primera = true;
  ws = enlace("/ws/control", recibir, async (si, cod) => {
    E.conectado = si; barra();
    if (cod === 4401) return entrada();
    if (si && !primera) { const n = await api("control").catch(() => null); if (n) { Object.assign(E, { juego: n.juego, dir: n.direccion, cola: n.cola, obs: n.obs }); refrescar(); } }
    primera = false;
  });
}
arrancar();
