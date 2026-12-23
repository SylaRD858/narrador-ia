import { h, $, $$, pinta, api, DEPORTES, deporteDe, fecha, hora, esBate } from "/web/comun.js";
import { E, hacer, avisar, ir } from "./app.js";

export let ligas = [], liga = null, eq = [], jug = [], per = [], temp = [], com = [], jue = [];
let vista;                      // a dónde volver después de guardar un formulario
export const usarVista = (v) => { vista = v; };
export const usarLiga = (id) => { liga = { id }; };
export const ROLES = { umpire: "Umpire", arbitro: "Árbitro", anotador: "Anotador oficial", compilador: "Compilador", director_campo: "Director de campo", otro: "Otro" };
export const hoy = () => new Date(Date.now() - new Date().getTimezoneOffset() * 6e4).toISOString().slice(0, 10);

export async function traer() {
  ligas = await api("datos/ligas");
  liga = ligas.find((l) => l.id === liga?.id) || ligas[0] || null;
  if (liga) [eq, jug, per, temp, com, jue] = await Promise.all([api("datos/equipos?liga_id=" + liga.id), api("datos/jugadores?liga_id=" + liga.id), api("datos/personal?liga_id=" + liga.id), api("datos/temporadas?liga_id=" + liga.id), api("datos/comerciales?liga_id=" + liga.id), api("juegos?liga_id=" + liga.id)]);
}
const puedeCrear = () => !E.web || E.yo?.dueno;
export const elegirLiga = () => h`<select id="s-liga" style="width:auto" aria-label="Liga">${ligas.map((l) => h`<option value="${l.id}" ${l.id === liga?.id ? "selected" : ""}>${l.nombre}</option>`)}</select>`;

export async function vistaDatos(caja) {
  vista = vistaDatos;
  if (!await hacer(traer)) return;
  if (!liga && !puedeCrear()) return pinta(caja, h`<p class="suave">Su cuenta todavía no tiene ligas asignadas. Pídaselo al dueño de la página.</p>`);
  if (!liga) return pinta(caja, h`<section class="panel" style="max-width:560px"><h2>Registre su primera liga</h2><p class="suave">Le guío paso a paso: deporte, estatutos, equipos con su logo y roster, personal y calendario.</p><div><button class="fuerte" data-asistente="nueva">Nueva liga</button></div></section>`);
  const act = temp.find((t) => t.activa);
  pinta(caja, h`<div class="fila" style="margin-bottom:14px">${elegirLiga()}<span class="suave">${deporteDe(liga)}, ${act ? act.nombre : "sin temporada activa"}</span><button data-form="liga" data-id="${liga.id}">Editar liga</button><button data-asistente="seguir">Completar paso a paso</button>${puedeCrear() ? h`<button data-asistente="nueva">Nueva liga</button>` : ""}<button data-form="temporada">Nueva temporada</button></div>
    <div class="dos"><div class="columna"><section class="panel"><div class="fila entre"><h2>Juegos</h2><button data-form="juego" ${eq.length < 2 ? "disabled" : ""}>Nuevo juego</button></div>${jue.length ? h`<ul class="lista">${juegosCerca().map((j) => h`<li><span class="crece">${j.visitante} en ${j.local}${["programado", "suspendido"].includes(j.estado) ? "" : h`, ${j.puntos_v} a ${j.puntos_l}`}<br><small class="suave">${fecha(j.fecha)}${j.hora ? ", " + hora(j.hora) : ""}, ${{ programado: "programado", en_vivo: "en vivo", final: "final", suspendido: "suspendido" }[j.estado]}</small></span><button data-preparar="${j.id}">Alineación</button>${E.web ? "" : h`<button class="fuerte" data-transmitir="${j.id}">Transmitir</button>`}</li>`)}</ul>` : h`<p class="suave">${eq.length < 2 ? "Agregue dos equipos para crear un juego." : "Sin juegos todavía."}</p>`}</section>
    <section class="panel"><div class="fila entre"><h2>Jugadores</h2><div class="fila"><button data-form="importar" ${eq.length ? "" : "disabled"}>Pegar lista</button><button data-form="jugador" ${eq.length ? "" : "disabled"}>Nuevo jugador</button></div></div><input id="filtro" placeholder="Buscar por nombre o equipo" aria-label="Buscar jugador"><div class="rueda" id="t-jug"></div></section></div>
    <div class="columna"><section class="panel"><div class="fila entre"><h2>Equipos</h2><button data-form="equipo">Nuevo equipo</button></div><ul class="lista">${eq.map((e) => h`<li>${insignia(e)}<span class="crece">${e.nombre} <span class="suave">${e.abreviatura}</span></span><button class="liso" data-form="equipo" data-id="${e.id}">Editar</button></li>`)}</ul></section>
    <section class="panel"><div class="fila entre"><h2>Personal del play</h2><button data-form="personal">Agregar</button></div><ul class="lista">${per.map((p) => h`<li><span class="crece">${p.nombre}<br><small class="suave">${ROLES[p.rol] || p.rol}${p.activo ? "" : ", inactivo"}</small></span><button class="liso" data-form="personal" data-id="${p.id}">Editar</button></li>`)}</ul></section>
    <section class="panel"><div class="fila entre"><h2>Comerciales</h2><button data-form="comercial">Agregar</button></div><ul class="lista">${com.map((c) => h`<li><span class="crece">${c.patrocinador}${c.activo ? "" : " (apagado)"}<br><small class="suave">${c.texto}</small></span><button class="liso" data-form="comercial" data-id="${c.id}">Editar</button></li>`)}</ul></section></div></div>`);
  tabla("");
}
function tabla(f) {
  const n = f.toLowerCase(), l = jug.filter((j) => (j.nombre + " " + (j.equipo || "")).toLowerCase().includes(n));
  pinta($("#t-jug"), h`<table><tr><th>#</th><th>Nombre</th><th>Equipo</th><th></th></tr>${l.slice(0, 150).map((j) => h`<tr><td>${j.numero}</td><td>${j.nombre}<br><small class="suave">${j.posicion}</small></td><td>${j.equipo || "Sin equipo"}</td><td><div class="fila" style="flex-wrap:nowrap"><button class="liso" data-form="jugador" data-id="${j.id}">Editar</button><button class="liso" data-form="traspaso" data-id="${j.id}">Traspaso</button><button class="liso" data-form="numeros" data-id="${j.id}">Números</button></div></td></tr>`)}</table>`);
}

// Los que tocan ahora: en pantalla, los próximos y los últimos jugados. El resto está en Calendario.
function juegosCerca() {
  const h0 = hoy(), prox = jue.filter((j) => j.estado === "programado" && j.fecha >= h0).reverse();
  return [...jue.filter((j) => j.estado === "en_vivo"), ...prox.slice(0, 8), ...jue.filter((j) => j.estado !== "en_vivo" && !prox.includes(j)).slice(0, 6)];
}

/* ───────── formularios ───────── */
export const campo = (n, t, v = "", extra = "") => h`<label>${t}<input name="${n}" value="${v ?? ""}" ${extra}></label>`;
const REQ = "required";
export const lista = (n, t, ops, v) => h`<label>${t}<select name="${n}">${ops.map(([k, x]) => h`<option value="${k}" ${String(k) === String(v ?? "") ? "selected" : ""}>${x}</option>`)}</select></label>`;
export const area = (n, t, v = "", filas = 3) => h`<label>${t}<textarea name="${n}" rows="${filas}">${v ?? ""}</textarea></label>`;
const activo = (x) => h`<label class="lado"><input type="checkbox" name="activo" ${x?.activo === 0 ? "" : "checked"}>Activo</label>`;
const equipos = () => eq.map((e) => [e.id, e.nombre]);
export const guarda = (tabla, id, d) => api(`datos/${tabla}${id ? "/" + id : ""}`, id ? "PUT" : "POST", d);

export const insignia = (e) => e.logo_url ? h`<img class="insignia" src="${e.logo_url}" alt="">` : h`<i class="muestra" style="background:${e.color}"></i>`;
export const campoImagen = (n, t, url) => h`<div class="imagen" data-imagen><img src="${url}" alt="" ${url ? "" : "hidden"}><label class="crece">${t}<input type="file" accept="image/*"></label><input type="hidden" name="${n}" value="${url}"><button type="button" class="liso" data-sin-imagen ${url ? "" : "hidden"}>Quitar</button></div>`;
export const campoRoster = () => h`${area("texto", "Una línea por jugador: número, nombre, posición. También puede pegar desde Excel.", "", 9)}<label>O cargue un archivo CSV o TXT<input type="file" accept=".csv,.txt" data-roster></label>`;
export const avisarImporte = (r) => { avisar(`${r.importados} jugadores agregados`); r.errores.slice(0, 4).forEach((e) => avisar(e, "error")); };
export function camposDeporte(x) {
  const r = JSON.parse(x?.reglas_json || "{}");
  return h`<label>Deporte<select name="deporte" data-deporte>${Object.entries(DEPORTES).map(([k, n]) => h`<option value="${k}" ${k === x?.deporte ? "selected" : ""}>${n}</option>`)}</select></label><div class="columna" data-otro ${x?.deporte === "generico" ? "" : "hidden"}>${campo("deporte_nombre", "¿Cuál deporte?", r.deporte_nombre, h`placeholder="Voleibol, fútbol…"`)}${campo("periodo_nombre", "¿En qué se divide el juego?", r.periodo_nombre, h`placeholder="set, tiempo, periodo"`)}</div>`;
}
// Reduce la imagen en el navegador antes de subirla.
async function subirImagen(archivo) {
  const url = URL.createObjectURL(archivo), img = new Image();
  try {
    img.src = url; await img.decode().catch(() => { throw new Error("No pude abrir esa imagen"); });
    const w = img.naturalWidth || 400, a = img.naturalHeight || 400, k = Math.min(1, 400 / Math.max(w, a)), c = document.createElement("canvas");
    c.width = Math.round(w * k); c.height = Math.round(a * k); c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
    const b = await new Promise((r) => c.toBlob(r, "image/webp", .88)), d = new FormData(); d.append("archivo", b, "imagen");
    return (await api("imagenes", "POST", d)).url;
  } finally { URL.revokeObjectURL(url); }
}
document.addEventListener("change", async (e) => {
  const t = e.target, caja = t.closest("[data-imagen]");
  if (caja && t.type === "file" && t.files[0]) {
    const u = await hacer(() => subirImagen(t.files[0]));
    if (u) { $("[type=hidden]", caja).value = u; $("img", caja).src = u; $("img", caja).hidden = $("[data-sin-imagen]", caja).hidden = false; }
    t.value = "";
  }
  if ("deporte" in t.dataset) { $("[data-otro]", t.form).hidden = t.value !== "generico"; $$("[data-bate]", t.form).forEach((x) => { x.hidden = !esBate(t.value); }); }
  if ("roster" in t.dataset && t.files[0]) {
    const b = await t.files[0].arrayBuffer(); let x;
    try { x = new TextDecoder("utf-8", { fatal: true }).decode(b); } catch { x = new TextDecoder("windows-1252").decode(b); }
    t.form.texto.value = x.replace(/^\ufeff/, "");
  }
});

const FORMAS = {
  liga: { de: (id) => ligas.find((l) => l.id === id), titulo: (x) => x ? "Editar liga" : "Nueva liga",
    html(x) { const r = JSON.parse(x?.reglas_json || "{}"), k = r.nocaut?.[0]; return h`${campo("nombre", "Nombre", x?.nombre, REQ)}<div class="par">${camposDeporte(x)}${campo("pais", "País", x?.pais ?? "República Dominicana")}</div>${campo("descripcion", "Descripción", x?.descripcion)}${campoImagen("logo_url", "Logo de la liga", x?.logo_url)}<div class="par"><label>Entradas o cuartos por juego<input name="tramos" type="number" min="1" max="20" value="${r.entradas || r.cuartos || ""}" placeholder="El normal del deporte"></label><span></span><label data-bate ${esBate(x?.deporte || "beisbol") ? "" : "hidden"}>Nocaut: diferencia de carreras<input name="dif" type="number" min="1" value="${k?.diferencia ?? ""}" placeholder="No aplica"></label><label data-bate ${esBate(x?.deporte || "beisbol") ? "" : "hidden"}>Nocaut: desde la entrada<input name="desde" type="number" min="1" value="${k?.desde ?? ""}"></label></div>`; },
    async guardar(d, x) { const r = JSON.parse(x?.reglas_json || "{}"); delete r.entradas; delete r.cuartos; delete r.nocaut; delete r.deporte_nombre; delete r.periodo_nombre; if (d.deporte === "generico") { r.deporte_nombre = d.deporte_nombre?.trim() || undefined; r.periodo_nombre = d.periodo_nombre?.trim() || undefined; } if (d.tramos) r[d.deporte === "baloncesto" ? "cuartos" : "entradas"] = +d.tramos; if (esBate(d.deporte) && d.dif && d.desde) r.nocaut = [{ diferencia: +d.dif, desde: +d.desde }]; const n = await guarda("ligas", x?.id, { ...d, reglas_json: r }); if (!x) { liga = { id: n.id }; await guarda("temporadas", null, { liga_id: n.id, nombre: "Temporada " + new Date().getFullYear(), activa: 1 }); } } },
  temporada: { titulo: () => "Nueva temporada", html: () => h`${campo("nombre", "Nombre", "", REQ)}<p class="suave">Pasará a ser la temporada activa. Las anteriores quedan guardadas con sus números.</p>`,
    async guardar(d) { for (const t of temp.filter((t) => t.activa)) await guarda("temporadas", t.id, { activa: 0 }); await guarda("temporadas", null, { ...d, liga_id: liga.id, activa: 1, inicio: hoy() }); } },
  equipo: { de: (id) => eq.find((e) => e.id === id), titulo: (x) => x ? "Editar equipo" : "Nuevo equipo", html: (x) => h`${campo("nombre", "Nombre", x?.nombre, REQ)}<div class="par"><label>Abreviatura (3 o 4 letras)<input name="abreviatura" maxlength="4" value="${x?.abreviatura}"></label>${campo("ciudad", "Ciudad", x?.ciudad)}<label>Color<input type="color" name="color" value="${x?.color || "#17499a"}"></label></div>${campoImagen("logo_url", "Logo", x?.logo_url)}`, guardar: (d, x) => guarda("equipos", x?.id, { ...d, liga_id: liga.id }) },
  jugador: { de: (id) => jug.find((j) => j.id === id), titulo: (x) => x ? "Editar jugador" : "Nuevo jugador", html: (x) => h`${campo("nombre", "Nombre completo", x?.nombre, REQ)}<div class="par">${campo("apodo", "Apodo", x?.apodo)}${campo("posicion", "Posición", x?.posicion)}${x ? "" : h`${lista("equipo_id", "Equipo", equipos())}${campo("numero", "Número")}`}</div>${campoImagen("foto_url", "Foto", x?.foto_url)}${area("notas", "Dato curioso confirmado (el narrador puede usarlo)", x?.notas)}`, guardar: (d, x) => guarda("jugadores", x?.id, d) },
  traspaso: { de: (id) => jug.find((j) => j.id === id), titulo: (x) => "Traspaso de " + x.nombre, html: (x) => h`<p class="suave">Ahora: ${x.equipo || "sin equipo"}. Su historial y sus números con ese equipo se conservan.</p>${lista("equipo_id", "Nuevo equipo", [["", "Queda libre, sin equipo"], ...equipos().filter(([i]) => i !== x.equipo_id)])}<div class="par">${campo("numero", "Número nuevo")}<label>Fecha<input type="date" name="fecha" value="${hoy()}" required></label></div>${campo("notas", "Notas")}`, guardar: (d, x) => api(`jugadores/${x.id}/traspaso`, "POST", { ...d, liga_id: liga.id }) },
  numeros: { de: (id) => jug.find((j) => j.id === id), titulo: (x) => "Números anteriores de " + x.nombre, html: () => h`<p class="suave">Lo que hizo antes de usar este sistema. Lo que se anote en vivo se suma aparte.</p><div class="par">${lista("temporada_id", "Temporada", temp.map((t) => [t.id, t.nombre]))}${lista("equipo_id", "Con el equipo", equipos())}</div><div class="par">${(esBate(liga.deporte) ? [["vb", "Turnos al bate"], ["h", "Hits"], ["hr", "Jonrones"], ["ci", "Carreras impulsadas"], ["robo", "Bases robadas"], ["k", "Ponches"]] : [["pts", "Puntos"]]).map(([k, t]) => h`<label>${t}<input type="number" min="0" name="${k}"></label>`)}</div>`, guardar: ({ temporada_id, equipo_id, ...datos }, x) => api(`jugadores/${x.id}/estadisticas`, "PUT", { temporada_id, equipo_id, datos }) },
  importar: { de: (id) => eq.find((e) => e.id === id), titulo: () => "Agregar jugadores", html: (x) => h`${lista("equipo_id", "Equipo", equipos(), x?.id)}${campoRoster()}`, async guardar(d) { const r = await api(`equipos/${d.equipo_id}/importar`, "POST", d); avisarImporte(r); } },
  personal: { de: (id) => per.find((p) => p.id === id), titulo: (x) => x ? "Editar persona" : "Agregar personal", html: (x) => h`${campo("nombre", "Nombre", x?.nombre, REQ)}${lista("rol", "Función", Object.entries(ROLES), x?.rol)}${activo(x)}`, guardar: (d, x) => guarda("personal", x?.id, { ...d, liga_id: liga.id }) },
  comercial: { de: (id) => com.find((c) => c.id === id), titulo: (x) => x ? "Editar comercial" : "Nuevo comercial", html: (x) => h`${campo("patrocinador", "Patrocinador", x?.patrocinador, REQ)}${area("texto", "Texto (se lee palabra por palabra)", x?.texto, 5)}${activo(x)}`, guardar: (d, x) => guarda("comerciales", x?.id, { ...d, liga_id: liga.id }) },
  juego: { titulo: () => "Nuevo juego", html: () => h`<div class="par">${lista("visitante_id", "Visitante", equipos())}${lista("local_id", "Local", equipos(), eq[1]?.id)}<label>Fecha<input type="date" name="fecha" value="${hoy()}"></label><label>Hora<input type="time" name="hora"></label>${campo("estadio", "Estadio o cancha")}</div>`, async guardar(d) { const r = await api("juegos", "POST", { ...d, liga_id: liga.id }); r.avisos.forEach((a) => avisar(a, "alerta")); } },
};
export function abrir(nombre, id) {
  const f = FORMAS[nombre], x = f.de?.(id), dlg = $("#dialogo");
  dlg.className = ""; dlg._html = null;
  pinta(dlg, h`<form><h2>${f.titulo(x)}</h2>${f.html(x)}<div class="fila"><button class="fuerte">Guardar</button><button type="button" data-cerrar>Cancelar</button></div></form>`);
  dlg.showModal();
  $("form", dlg).onsubmit = async (e) => {
    e.preventDefault(); e.stopPropagation();
    const d = Object.fromEntries(new FormData(e.target)); $$("[type=checkbox]", e.target).forEach((c) => d[c.name] = c.checked ? 1 : 0);
    if (await hacer(() => f.guardar(d, x))) { dlg.close(); vista($("#vista")); }
  };
}
export async function preparar(id) {
  const g = await hacer(() => api(`juegos/${id}/preparar`)); if (!g) return;
  const bate = esBate(g.deporte), dlg = $("#dialogo"), de = (j) => g.alineacion.find((a) => a.jugador_id === j.id), nueva = !g.alineacion.length;
  dlg.className = "ancho"; dlg._html = null;
  pinta(dlg, h`<form><h2>${g.visitante} en ${g.local}</h2><p class="suave">${bate ? "Escriba el turno al bate (1, 2, 3…). Marque también a los lanzadores y suplentes que estén presentes." : "Marque a los jugadores presentes."}</p><div class="par">${["v", "l"].map((l) => h`<div><h3 style="margin-bottom:6px">${l === "v" ? g.visitante : g.local}</h3>${bate ? h`<label>Lanzador abridor<select name="lan_${l}"><option value="">Sin definir</option>${g.roster[l].map((j) => h`<option value="${j.id}" ${/lanzador|pitcher/i.test(j.posicion || "") && g.estado === "programado" ? "selected" : ""}>${j.nombre}</option>`)}</select></label>` : ""}<table>${g.roster[l].map((j) => h`<tr data-j="${j.id}" data-l="${l}" data-pos="${j.posicion}" data-num="${j.numero}"><td><label class="lado"><input type="checkbox" ${nueva || de(j) ? "checked" : ""}>${j.numero ? "#" + j.numero + " " : ""}${j.nombre}</label></td>${bate ? h`<td style="width:74px"><input type="number" min="1" max="20" value="${de(j)?.orden ?? ""}" aria-label="Turno de ${j.nombre}"></td>` : ""}</tr>`)}</table></div>`)}</div>
    <h3>Personal asignado</h3><div class="par">${g.disponibles.map((p) => { const a = g.personal.find((x) => x.personal_id === p.id); return h`<div class="fila" data-p="${p.id}"><label class="lado crece"><input type="checkbox" ${a ? "checked" : ""}>${p.nombre}</label><select style="width:auto" aria-label="Función de ${p.nombre}">${["principal", "primera", "segunda", "tercera", "anotador", "compilador", "director de campo"].map((x) => h`<option ${(a?.funcion || ({ anotador: "anotador", compilador: "compilador", director_campo: "director de campo" }[p.rol])) === x ? "selected" : ""}>${x}</option>`)}</select></div>`; })}</div><div class="fila"><button class="fuerte">${E.web ? "Guardar" : "Guardar y poner en pantalla"}</button><button type="button" data-cerrar>Cancelar</button></div></form>`);
  dlg.showModal();
  $("form", dlg).onsubmit = async (e) => {
    e.preventDefault(); e.stopPropagation();
    const alineacion = $$("tr[data-j]", dlg).filter((t) => $("[type=checkbox]", t).checked).map((t) => ({ jugador_id: +t.dataset.j, lado: t.dataset.l, orden: +$("[type=number]", t)?.value || null, posicion: t.dataset.pos, numero: t.dataset.num }));
    const personal = $$("[data-p]", dlg).filter((t) => $("input", t).checked).map((t) => ({ personal_id: +t.dataset.p, funcion: $("select", t).value }));
    const lanzadores = Object.fromEntries(["v", "l"].map((l) => [l, e.target["lan_" + l]?.value || null]));
    if (await hacer(() => api(`juegos/${id}/preparar`, "PUT", { alineacion, personal, lanzadores }), "Alineación guardada")) { dlg.close(); E.web ? vista($("#vista")) : ir("vivo"); }
  };
}

/* ───────── reglamentos ───────── */
export async function vistaReglas(caja) {
  vista = vistaReglas;
  if (!await hacer(traer)) return;
  if (!liga) return pinta(caja, h`<p class="suave">Primero registre una liga en Ligas y juegos.</p>`);
  const rs = await hacer(() => api("reglamentos?liga_id=" + liga.id)) || [];
  pinta(caja, h`<div class="fila" style="margin-bottom:14px">${elegirLiga()}</div><div class="dos"><section class="panel"><h2>Consultar</h2><form id="f-buscar" class="fila"><input name="q" class="crece" required placeholder="nocaut, lluvia, artículo 4…" aria-label="Buscar"><button class="fuerte">Buscar</button></form><div id="hallado"></div></section>
    <div class="columna"><form class="panel" id="f-subir"><h2>Subir estatutos o reglamento</h2>${campo("nombre", "Nombre", "", h`placeholder="Reglamento 2027"`)}<label>Archivo (PDF, Word, TXT o MD)<input type="file" name="archivo" accept=".pdf,.docx,.txt,.md" required></label><div><button class="fuerte">Subir</button></div></form>
    <section class="panel"><h2>Cargados</h2>${rs.length ? h`<ul class="lista">${rs.map((r) => h`<li><span class="crece">${r.nombre}<br><small class="suave">${r.archivo}, ${r.trozos} partes</small></span><button class="liso" data-borra-regla="${r.id}">Borrar</button></li>`)}</ul>` : h`<p class="suave">Ninguno. Sin reglamento, la IA no citará reglas.</p>`}</section></div></div>`);
}
document.addEventListener("submit", async (e) => {
  const f = e.target;
  if (f.id === "f-buscar") { e.preventDefault(); const r = await hacer(() => api(`publico/liga/${liga.id}/reglas?q=${encodeURIComponent(f.q.value)}`)); if (r) pinta($("#hallado"), r.length ? h`<ul class="lista">${r.map((t) => h`<li><span class="crece"><b>${[t.articulo, t.titulo].filter(Boolean).join(". ") || t.reglamento}</b><br>${t.texto}</span>${t.articulo && !E.web ? h`<button data-cmd="/senalar ${t.articulo}" ${E.juego ? "" : "disabled"}>Citar al aire</button>` : ""}</li>`)}</ul>` : h`<p class="suave">No hay nada sobre eso en lo cargado.</p>`); }
  if (f.id === "f-subir") { e.preventDefault(); const d = new FormData(f); d.append("liga_id", liga.id); const b = $("button", f); b.disabled = true; const r = await hacer(() => api("reglamentos", "POST", d)); b.disabled = false; if (r) { avisar(`Listo: ${r.articulos} artículos reconocidos`); vista($("#vista")); } }
});
document.addEventListener("change", (e) => { if (e.target.id === "s-liga") { liga = { id: +e.target.value }; vista($("#vista")); } });
document.addEventListener("input", (e) => { if (e.target.id === "filtro") tabla(e.target.value); });
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button"); if (!b) return; const d = b.dataset;
  if (d.asistente) { if (d.asistente === "nueva") usarLiga(null); ir("asistente"); }
  if ("sinImagen" in d) { const c = b.closest("[data-imagen]"); $("[type=hidden]", c).value = ""; $("img", c).hidden = b.hidden = true; }
  if (d.form) abrir(d.form, +d.id);
  if ("cerrar" in d) $("#dialogo").close();
  if (d.preparar) preparar(+d.preparar);
  if (d.transmitir) { if (await hacer(() => api(`juegos/${d.transmitir}/cargar`, "POST"))) ir("vivo"); }
  if (d.borraRegla && confirm("¿Borrar este reglamento? La IA dejará de citarlo.")) { await hacer(() => api("reglamentos/" + d.borraRegla, "DELETE")); vista($("#vista")); }
});
