// Alta de una liga paso a paso. Cada paso se guarda al momento: se puede salir y seguir luego.
import { h, $, pinta, api, esBate } from "/web/comun.js";
import { hacer, avisar, ir } from "./app.js";
import * as D from "./datos.js";
import { pintarGenerador } from "./calendario.js";

const PASOS = ["La liga", "Estatutos", "Equipos y roster", "Personal", "Calendario"];
let paso = 0, reglamentos = [];

export async function vistaAsistente(caja, entrando) {
  if (entrando) paso = 0;
  const nueva = D.liga?.id == null && D.liga !== null;     // usarLiga(null) marca una liga por crear
  if (!nueva) { if (!await hacer(D.traer)) return; }
  D.usarVista(vistaAsistente);
  const l = nueva ? null : D.liga;
  if (!l) paso = 0;
  reglamentos = l ? await hacer(() => api("reglamentos?liga_id=" + l.id)) || [] : [];
  const hecho = l ? [true, reglamentos.length, D.eq.length > 1 && D.jug.length, D.per.length, D.jue.length] : [];
  pinta(caja, h`<ol class="pasos">${PASOS.map((p, i) => h`<li><button data-paso="${i}" class="${hecho[i] ? "hecho" : ""}" ${i === paso ? h`aria-current="step"` : ""} ${!l && i ? "disabled" : ""}><b>${hecho[i] ? "✓" : i + 1}</b>${p}</button></li>`)}</ol><div id="paso"></div>`);
  [pLiga, pReglas, pEquipos, pPersonal, pCalendario][paso]($("#paso"), l);
}
const pie = (seguir = "Continuar") => h`<div class="pie-paso">${paso ? h`<button type="button" data-paso="${paso - 1}">Atrás</button>` : ""}<button type="button" class="fuerte" data-paso="${paso + 1}">${seguir}</button></div>`;

function pLiga(c, x) {
  const r = JSON.parse(x?.reglas_json || "{}"), k = r.nocaut?.[0];
  pinta(c, h`<form class="panel" id="a-liga" style="max-width:720px"><h2>${x ? "Datos de la liga" : "¿Qué liga es y qué se juega?"}</h2>${D.campo("nombre", "Nombre de la liga", x?.nombre, "required")}<div class="par">${D.camposDeporte(x)}</div>
    ${D.campoImagen("logo_url", "Logo de la liga", x?.logo_url)}<div class="par">${x ? "" : D.campo("temporada", "Temporada", "Temporada " + new Date().getFullYear(), "required")}${D.campo("pais", "País", x?.pais ?? "República Dominicana")}</div>${D.campo("descripcion", "Lugar o descripción", x?.descripcion)}
    <h3>Reglas del marcador</h3><div class="par"><label>Entradas, cuartos o sets por juego<input name="tramos" type="number" min="1" max="20" value="${r.entradas || r.cuartos || ""}" placeholder="Lo normal del deporte"></label><span></span><label data-bate ${esBate(x?.deporte || "beisbol") ? "" : "hidden"}>Nocaut: diferencia de carreras<input name="dif" type="number" min="1" value="${k?.diferencia}" placeholder="No aplica"></label><label data-bate ${esBate(x?.deporte || "beisbol") ? "" : "hidden"}>Nocaut: desde la entrada<input name="desde" type="number" min="1" value="${k?.desde}"></label></div>
    <div class="fila"><button class="fuerte">Guardar y continuar</button>${x ? "" : h`<button type="button" data-ir="datos">Cancelar</button>`}</div></form>`);
  $("#a-liga").onsubmit = async (e) => {
    e.preventDefault(); e.stopPropagation();
    const d = Object.fromEntries(new FormData(e.target)), n = { ...r };
    for (const q of ["entradas", "cuartos", "nocaut", "deporte_nombre", "periodo_nombre"]) delete n[q];
    if (d.deporte === "generico") { if (!d.deporte_nombre.trim()) return avisar("Escriba cuál es el deporte", "error"); n.deporte_nombre = d.deporte_nombre.trim(); if (d.periodo_nombre.trim()) n.periodo_nombre = d.periodo_nombre.trim(); }
    if (d.tramos) n[d.deporte === "baloncesto" ? "cuartos" : "entradas"] = +d.tramos;
    if (esBate(d.deporte) && d.dif && d.desde) n.nocaut = [{ diferencia: +d.dif, desde: +d.desde }];
    const ok = await hacer(async () => {
      const g = await D.guarda("ligas", x?.id, { ...d, reglas_json: n });
      if (!x) { D.usarLiga(g.id); await D.guarda("temporadas", null, { liga_id: g.id, nombre: d.temporada, activa: 1, inicio: D.hoy() }); }
      return true;
    });
    if (ok) mover(1);
  };
}
function pReglas(c) {
  pinta(c, h`<div class="dos"><form class="panel" id="f-subir"><h2>Estatutos y reglamento</h2><p class="suave">La IA solo cita lo que esté en estos documentos. Puede subir varios.</p>${D.campo("nombre", "Nombre", "", h`placeholder="Reglamento de juego"`)}<label>Archivo (PDF, Word, TXT o MD)<input type="file" name="archivo" accept=".pdf,.docx,.txt,.md" required></label><div><button>Subir documento</button></div></form>
    <section class="panel"><h2>Cargados</h2>${reglamentos.length ? h`<ul class="lista">${reglamentos.map((r) => h`<li><span class="crece">${r.nombre}<br><small class="suave">${r.archivo}</small></span><button class="liso" data-borra-regla="${r.id}">Borrar</button></li>`)}</ul>` : h`<p class="suave">Ninguno. Si no lo tiene a mano, continúe y súbalo después.</p>`}</section></div>${pie()}`);
}
function pEquipos(c) {
  const n = (id) => D.jug.filter((j) => j.equipo_id === id).length;
  pinta(c, h`<div class="dos"><form class="panel" id="a-equipo"><h2>Agregar equipo</h2><div class="par">${D.campo("nombre", "Nombre", "", "required")}<label>Abreviatura<input name="abreviatura" maxlength="4" placeholder="Automática"></label></div><div class="par">${D.campo("ciudad", "Ciudad o barrio")}<label>Color<input type="color" name="color" value="#17499a"></label></div>${D.campoImagen("logo_url", "Logo", "")}<h3>Roster</h3>${D.campoRoster()}<div><button>Agregar equipo</button></div></form>
    <section class="panel"><h2>Equipos (${D.eq.length})</h2>${D.eq.length ? h`<ul class="lista">${[...D.eq].reverse().map((e) => h`<li>${D.insignia(e)}<span class="crece">${e.nombre}<br><small class="suave">${n(e.id)} jugadores</small></span><button class="liso" data-form="importar" data-id="${e.id}">Jugadores</button><button class="liso" data-form="equipo" data-id="${e.id}">Editar</button></li>`)}</ul>` : h`<p class="suave">Todavía ninguno. Hacen falta dos para el calendario.</p>`}</section></div>${pie()}`);
  $("#a-equipo").onsubmit = async (e) => {
    e.preventDefault(); e.stopPropagation();
    const { texto, ...d } = Object.fromEntries(new FormData(e.target)), b = $("button:not([type])", e.target);
    b.disabled = true;
    const r = await hacer(async () => { const q = await D.guarda("equipos", null, { ...d, liga_id: D.liga.id }); if (texto.trim()) D.avisarImporte(await api(`equipos/${q.id}/importar`, "POST", { texto })); return true; });
    b.disabled = false;
    if (r) mover(0);
  };
}
function pPersonal(c) {
  pinta(c, h`<div class="dos"><form class="panel" id="a-persona"><h2>Árbitros, anotadores y directores</h2>${D.campo("nombre", "Nombre", "", "required")}${D.lista("rol", "Función", Object.entries(D.ROLES))}<div><button>Agregar</button></div></form>
    <section class="panel"><h2>Registrados (${D.per.length})</h2><ul class="lista">${D.per.map((p) => h`<li><span class="crece">${p.nombre}<br><small class="suave">${D.ROLES[p.rol] || p.rol}</small></span><button class="liso" data-form="personal" data-id="${p.id}">Editar</button></li>`)}</ul>${D.per.length ? "" : h`<p class="suave">Ninguno todavía.</p>`}</section></div>${pie()}`);
  $("#a-persona").onsubmit = async (e) => {
    e.preventDefault(); e.stopPropagation();
    const d = Object.fromEntries(new FormData(e.target));
    if (await hacer(() => D.guarda("personal", null, { ...d, liga_id: D.liga.id, activo: 1 }))) { await vistaAsistente($("#vista")); $("#a-persona [name=nombre]").focus(); }
  };
}
function pCalendario(c) {
  pinta(c, h`<div id="gen"></div><div class="pie-paso"><button data-paso="3">Atrás</button><button data-ir="datos">Terminar sin calendario</button></div>`);
  pintarGenerador($("#gen"));
}
async function mover(n) { paso += n; $("#vista")._html = null; await vistaAsistente($("#vista")); scrollTo(0, 0); }
document.addEventListener("click", (e) => { const b = e.target.closest("[data-paso]"); if (b) mover(+b.dataset.paso - paso); });
