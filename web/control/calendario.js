import { h, $, $$, pinta, api, fecha, hora, dia } from "/web/comun.js";
import { hacer, avisar, ir } from "./app.js";
import * as D from "./datos.js";

const MESES = "Enero Febrero Marzo Abril Mayo Junio Julio Agosto Septiembre Octubre Noviembre Diciembre".split(" ");
const SEMANA = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"];
const LARGO = { programado: "Programado", en_vivo: "En vivo", final: "Final", suspendido: "Suspendido" };
let mes = null, equipo = "", prop = null, semilla = null, saltar = [];
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const nombre = (id) => D.eq.find((e) => e.id === id)?.nombre;
const movible = (j) => j.estado === "programado" || j.estado === "suspendido";

export async function vistaCalendario(caja, entrando) {
  if (!await hacer(D.traer)) return;
  D.usarVista(vistaCalendario);
  if (!D.liga) return pinta(caja, h`<section class="panel" style="max-width:560px"><h2>Primero registre una liga</h2><div><button class="fuerte" data-asistente="nueva">Nueva liga</button></div></section>`);
  if (entrando) { const p = [...D.jue].reverse().find((j) => j.fecha >= D.hoy()); mes = (p?.fecha || D.hoy()).slice(0, 7); }
  if (!D.eq.some((e) => String(e.id) === equipo)) equipo = "";
  const js = [...D.jue].reverse().filter((j) => !equipo || [j.visitante_id, j.local_id].includes(+equipo)), [a, m] = mes.split("-").map(Number);
  const ini = new Date(a, m - 1, 1 - (new Date(a, m - 1, 1).getDay() + 6) % 7), celdas = Array.from({ length: 42 }, (_, i) => new Date(ini.getFullYear(), ini.getMonth(), ini.getDate() + i)).filter((d, i, t) => i < 35 || t[35].getMonth() === m - 1);
  const ficha = (j) => h`<button class="ficha ${j.estado}" data-juego="${j.id}" draggable="${movible(j)}" style="--c:${j.local_color}">${j.visitante_abr} en ${j.local_abr}${j.estado === "final" ? `, ${j.puntos_v}-${j.puntos_l}` : ""}<small>${j.estado === "suspendido" ? "Suspendido" : hora(j.hora)}</small></button>`;
  const delMes = js.filter((j) => j.fecha.startsWith(mes)), susp = js.filter((j) => j.estado === "suspendido");
  pinta(caja, h`<div class="fila" style="margin-bottom:14px">${D.elegirLiga()}<select id="c-equipo" style="width:auto" aria-label="Equipo"><option value="">Todos los equipos</option>${D.eq.map((e) => h`<option value="${e.id}" ${String(e.id) === equipo ? "selected" : ""}>${e.nombre}</option>`)}</select><button class="fuerte" id="c-armar" ${D.eq.length < 2 ? "disabled" : ""}>Armar calendario</button><button data-form="juego" ${D.eq.length < 2 ? "disabled" : ""}>Añadir un juego</button></div>
    <div id="gen" style="margin-bottom:14px"></div>
    ${susp.length ? h`<p class="aviso leve" style="margin-bottom:14px">${susp.length === 1 ? "Hay un juego suspendido" : `Hay ${susp.length} juegos suspendidos`} por reponer. ${susp.slice(0, 4).map((j) => h`<button class="liso" data-juego="${j.id}">${j.visitante_abr} en ${j.local_abr}, ${fecha(j.fecha)}</button>`)}</p>` : ""}
    <div class="fila" style="margin-bottom:10px"><button data-mes="-1" aria-label="Mes anterior">‹</button><h2 style="min-width:150px;text-align:center">${MESES[m - 1]} ${a}</h2><button data-mes="1" aria-label="Mes siguiente">›</button><span class="suave chico">${delMes.length} juegos. Toque uno para cambiarlo${matchMedia("(pointer: fine)").matches ? " o arrástrelo a otro día" : ""}.</span></div>
    <div class="mes">${SEMANA.map((s) => h`<div class="cab">${s}</div>`)}${celdas.map((d) => { const f = iso(d); return h`<div class="celda ${d.getMonth() === m - 1 ? "" : "fuera"} ${f === D.hoy() ? "hoy" : ""}" data-dia="${f}"><small class="suave">${d.getDate()}</small>${js.filter((j) => j.fecha === f).map(ficha)}</div>`; })}</div>
    <div class="solo-movil panel">${delMes.length ? h`<ul class="lista">${delMes.map((j) => h`<li><span class="crece">${j.visitante} en ${j.local}<br><small class="suave">${dia(j.fecha)}, ${fecha(j.fecha)} ${hora(j.hora)}</small></span><button data-juego="${j.id}">Cambiar</button></li>`)}</ul>` : h`<p class="suave">Sin juegos este mes.</p>`}</div>`);
}

/* ───────── un juego ───────── */
async function abrirJuego(id) {
  const j = D.jue.find((x) => x.id === id), dlg = $("#dialogo"), m = movible(j); dlg.className = ""; dlg._html = null;
  pinta(dlg, h`<form><h2>${j.visitante} en ${j.local}</h2><p class="suave">${LARGO[j.estado]}${j.jornada ? `, jornada ${j.jornada}` : ""}${j.estado === "final" ? `, ${j.puntos_v} a ${j.puntos_l}` : ""}</p>
    ${m ? h`<div class="par"><label>Fecha<input type="date" name="fecha" value="${j.fecha}" required></label><label>Hora<input type="time" name="hora" value="${j.hora}"></label></div>${D.campo("estadio", "Estadio o cancha", j.estadio)}<div id="libres" class="fila"></div>` : ""}
    <div class="par" id="res" hidden><label>${j.visitante}<input type="number" min="0" max="300" id="r-v" value="${j.estado === "final" ? j.puntos_v : ""}"></label><label>${j.local}<input type="number" min="0" max="300" id="r-l" value="${j.estado === "final" ? j.puntos_l : ""}"></label><div class="fila"><button type="button" class="fuerte" data-guardar-res>Guardar resultado</button>${j.estado === "final" ? h`<button type="button" class="liso" data-quitar-res>Quitar resultado</button>` : ""}</div></div>
    <div class="fila">${m ? h`<button class="fuerte">${j.estado === "suspendido" ? "Reponer en esta fecha" : "Guardar"}</button>` : ""}${m || j.estado === "final" ? h`<button type="button" data-resultado>${j.estado === "final" ? "Corregir resultado" : "Poner resultado"}</button>` : ""}${j.estado === "programado" ? h`<button type="button" data-suspender>Suspender</button>` : ""}<button type="button" data-preparar="${j.id}">Alineación</button>${j.estado === "programado" ? h`<button type="button" class="liso" data-borrar-juego>Borrar</button>` : ""}<button type="button" class="liso" data-cerrar>Cerrar</button></div></form>`);
  if (!dlg.open) dlg.showModal();
  const cambiar = async (d, dicho) => { const r = await hacer(() => api("juegos/" + id, "PUT", d), dicho); if (r) { r.avisos.forEach((a) => avisar(a, "alerta")); dlg.close(); vistaCalendario($("#vista")); } };
  $("form", dlg).onsubmit = (e) => { e.preventDefault(); e.stopPropagation(); cambiar({ ...Object.fromEntries(new FormData(e.target)), estado: "programado" }, "Juego guardado"); };
  const resultado = async (d, dicho) => { if (await hacer(() => api(`juegos/${id}/resultado`, "PUT", d), dicho)) { dlg.close(); vistaCalendario($("#vista")); } };
  const bt = (s, f) => { const b = $(s, dlg); if (b) b.onclick = f; };
  bt("[data-resultado]", () => { $("#res").hidden = false; $("#r-v").focus(); });
  bt("[data-guardar-res]", () => { const v = $("#r-v").value, l = $("#r-l").value; if (v === "" || l === "") return avisar("Ponga los dos marcadores", "error"); resultado({ v: +v, l: +l }, "Resultado guardado"); });
  bt("[data-quitar-res]", () => resultado({ quitar: true }, "Resultado quitado"));
  if ($("[data-suspender]", dlg)) $("[data-suspender]", dlg).onclick = () => cambiar({ estado: "suspendido" }, "Juego suspendido");
  if ($("[data-borrar-juego]", dlg)) $("[data-borrar-juego]", dlg).onclick = async () => { if (confirm("¿Borrar este juego del calendario?") && await hacer(() => api("juegos/" + id, "DELETE"))) { dlg.close(); vistaCalendario($("#vista")); } };
  if (!m) return;
  const l = await api(`juegos/${id}/fechas-libres`).catch(() => []);
  if (l.length && $("#libres")) pinta($("#libres"), h`<span class="suave chico" style="width:100%">Fechas libres para los dos equipos:</span>${l.map((x) => h`<button type="button" data-libre="${JSON.stringify(x)}">${dia(x.fecha)} ${fecha(x.fecha).split(" ").slice(0, 2).join(" ")}, ${hora(x.hora)}${x.estadio ? ", " + x.estadio : ""}</button>`)}`);
}

/* ───────── generador ───────── */
export function pintarGenerador(c) {
  if (D.eq.length < 2) return pinta(c, h`<section class="panel"><h2>Calendario</h2><p class="suave">Agregue al menos dos equipos para armarlo.</p></section>`);
  const g = JSON.parse(D.liga.calendario_json || "{}"), dias = g.dias || { 5: ["15:00", "17:00"], 6: ["10:00", "15:00"] }, hay = D.jue.filter((j) => j.estado === "programado").length;
  prop = null; semilla = null; saltar = g.saltar || [];
  pinta(c, h`<div class="dos"><form class="panel" id="c-form"><h2>Armar el calendario</h2><p class="suave">Todos contra todos. Le muestro la propuesta antes de guardar nada.</p>
    <div class="par"><label>Primer día<input type="date" name="inicio" required value="${g.inicio >= D.hoy() ? g.inicio : D.hoy()}"></label><label>Fecha límite (opcional)<input type="date" name="fin" value="${g.fin}"></label><label>Veces que se enfrenta cada pareja<input type="number" name="vueltas" min="1" max="10" value="${g.vueltas || 2}"></label><label>Máximo de juegos por equipo a la semana<input type="number" name="max_semana" min="1" max="7" value="${g.max_semana}" placeholder="Sin límite"></label></div>
    <h3>Días y horas</h3>${SEMANA.map((s, i) => h`<div class="dia-juego" data-d="${i}"><label class="lado"><input type="checkbox" ${dias[i] ? "checked" : ""}>${s}</label>${[0, 1, 2].map((k) => h`<input type="time" value="${dias[i]?.[k]}" aria-label="${s}, juego ${k + 1}">`)}</div>`)}
    ${D.area("canchas", "Canchas o estadios, una por línea", (g.canchas || []).join("\n"), 2)}
    <label>Días sin juego (feriados, patronales)<input type="date" id="c-salta"></label><div class="fila" id="c-saltos"></div>
    <details><summary>Equipos que participan</summary><div class="par" style="margin-top:8px">${D.eq.map((e) => h`<label class="lado"><input type="checkbox" name="eq" value="${e.id}" checked>${e.nombre}</label>`)}</div></details>
    ${hay ? h`<label class="lado"><input type="checkbox" name="reemplazar" checked>Reemplazar los ${hay} juegos programados que no se han jugado</label>` : ""}
    <div><button class="fuerte">Ver propuesta</button></div></form><section class="panel" id="c-prop"><h2>Propuesta</h2><p class="suave">Aparecerá aquí.</p></section></div>`);
  saltos();
}
const saltos = () => pinta($("#c-saltos"), h`${saltar.map((f) => h`<button type="button" data-quita-salto="${f}" aria-label="Quitar ${fecha(f)}">${fecha(f)} ×</button>`)}`);
function leer(f) {
  const dias = {};
  $$("[data-d]", f).forEach((r) => { const hs = $$("[type=time]", r).map((i) => i.value).filter(Boolean); if ($("[type=checkbox]", r).checked) dias[r.dataset.d] = hs; });
  return { equipos: $$("[name=eq]:checked", f).map((i) => +i.value), semilla, reemplazar: !!f.reemplazar?.checked,
    config: { inicio: f.inicio.value, fin: f.fin.value || null, vueltas: +f.vueltas.value, max_semana: +f.max_semana.value || null, dias, canchas: f.canchas.value.split("\n"), saltar } };
}
async function proponer(f) {
  const q = leer(f), r = await hacer(() => api(`ligas/${D.liga.id}/calendario/proponer`, "POST", q)); if (!r) return;
  prop = { ...r, reemplazar: q.reemplazar };
  const js = r.juegos, por = {}; js.forEach((j) => (por[j.jornada] ||= []).push(j));
  pinta($("#c-prop"), h`<h2>Propuesta: ${js.length} juegos</h2>${js.length ? h`<p>Del ${fecha(js[0].fecha)} al ${fecha(js.at(-1).fecha)}.</p>` : ""}${r.avisos.map((a) => h`<p class="aviso leve">${a}</p>`)}
    <div class="fila"><button class="fuerte" id="c-guardar" ${js.length ? "" : "disabled"}>Guardar calendario</button><button id="c-mezclar">Mezclar de nuevo</button></div>
    <details><summary>Juegos en casa y de visita</summary><table>${Object.entries(r.balance).map(([e, b]) => h`<tr><td>${nombre(+e)}</td><td>${b.local} en casa</td><td>${b.visita} de visita</td></tr>`)}</table></details>
    <div style="max-height:560px;overflow:auto">${Object.entries(por).map(([n, l]) => h`<h3 style="margin-top:10px">Jornada ${n}</h3><table>${l.map((j) => h`<tr><td>${dia(j.fecha).slice(0, 3)} ${fecha(j.fecha)}<br><small class="suave">${hora(j.hora)}</small></td><td>${nombre(j.visitante_id)} en ${nombre(j.local_id)}<br><small class="suave">${j.estadio}</small></td></tr>`)}</table>`)}</div>`);
  if (innerWidth < 760) $("#c-prop").scrollIntoView();
}

document.addEventListener("submit", (e) => { if (e.target.id === "c-form") { e.preventDefault(); proponer(e.target); } });
document.addEventListener("change", (e) => {
  if (e.target.id === "c-equipo") { equipo = e.target.value; vistaCalendario($("#vista")); }
  if (e.target.id === "c-salta" && e.target.value) { saltar = [...new Set([...saltar, e.target.value])].sort(); e.target.value = ""; saltos(); }
  if (e.target.closest("[data-d]") && e.target.type === "checkbox" && e.target.checked) { const t = $("[type=time]", e.target.closest("[data-d]")); if (!t.value) t.value = "15:00"; }
});
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button"); if (!b) return; const d = b.dataset;
  if (d.mes) { const [a, m] = mes.split("-").map(Number); mes = iso(new Date(a, m - 1 + +d.mes, 1)).slice(0, 7); vistaCalendario($("#vista")); }
  if (d.juego) abrirJuego(+d.juego);
  if (d.libre) { const x = JSON.parse(d.libre), f = b.closest("form"); f.fecha.value = x.fecha; f.hora.value = x.hora; f.estadio.value = x.estadio; }
  if (d.quitaSalto) { saltar = saltar.filter((f) => f !== d.quitaSalto); saltos(); }
  if (b.id === "c-armar") pintarGenerador($("#gen"));
  if (b.id === "c-mezclar") { semilla = Math.floor(Math.random() * 1e9); proponer($("#c-form")); }
  if (b.id === "c-guardar") { b.disabled = true; const r = await hacer(() => api(`ligas/${D.liga.id}/calendario`, "POST", prop)); b.disabled = false; if (r) { avisar(`${r.guardados} juegos en el calendario`); ir("calendario"); } }
});
// Arrastrar un juego a otro día
let lleva = null;
document.addEventListener("dragstart", (e) => { lleva = e.target.dataset?.juego || null; });
document.addEventListener("dragover", (e) => { const c = e.target.closest?.("[data-dia]"); if (lleva && c) { e.preventDefault(); $$(".encima").forEach((x) => x.classList.remove("encima")); c.classList.add("encima"); } });
document.addEventListener("dragend", () => { lleva = null; $$(".encima").forEach((x) => x.classList.remove("encima")); });
document.addEventListener("drop", async (e) => {
  const c = e.target.closest?.("[data-dia]"); if (!lleva || !c) return; e.preventDefault();
  const id = lleva; lleva = null;
  const r = await hacer(() => api("juegos/" + id, "PUT", { fecha: c.dataset.dia, estado: "programado" }), "Movido al " + fecha(c.dataset.dia));
  if (r) { r.avisos.forEach((a) => avisar(a, "alerta")); vistaCalendario($("#vista")); }
});
