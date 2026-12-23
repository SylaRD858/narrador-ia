// Cuentas del panel en internet.
import { h, $, $$, pinta, api, fecha } from "/web/comun.js";
import { E, hacer, avisar } from "./app.js";

let us = [], ligas = [], pcs = [];
export async function vistaUsuarios(caja) {
  const r = await hacer(async () => Promise.all([api("usuarios"), api("datos/ligas"), api("dispositivos")])); if (!r) return;
  [us, ligas, pcs] = r;
  const de = (u) => u.rol === "dueno" ? "Todas las ligas" : u.ligas.map((i) => ligas.find((l) => l.id === i)?.nombre).filter(Boolean).join(", ") || "Sin ligas asignadas";
  pinta(caja, h`<section class="panel" style="max-width:820px"><div class="fila entre"><h2>Quién puede entrar</h2><button class="fuerte" data-usuario="0">Nueva cuenta</button></div><p class="suave">Una cuenta de liga solo ve y cambia las ligas que usted le asigne.</p>
    <ul class="lista">${us.map((u) => h`<li><span class="crece">${u.nombre} <span class="suave">${u.usuario}</span>${u.activo ? "" : h` <span class="sale">sin acceso</span>`}<br><small class="suave">${u.rol === "dueno" ? "Dueño. " : ""}${de(u)}</small></span><button data-usuario="${u.id}">Editar</button></li>`)}</ul></section>
    <section class="panel" style="max-width:820px;margin-top:14px"><h2>PCs de transmisión</h2>${pcs.length ? h`<ul class="lista">${pcs.map((p) => h`<li><span class="crece">${p.nombre}<br><small class="suave">Conectada el ${fecha(p.creado)}</small></span><button data-quita-pc="${p.id}">Quitar</button></li>`)}</ul>` : h`<p class="suave">Ninguna. Una PC se conecta sola al entrar en el programa con la cuenta del dueño.</p>`}</section>`);
}
const azar = () => { const a = "abcdefghjkmnpqrstuvwxyz23456789"; return Array.from(crypto.getRandomValues(new Uint32Array(12)), (n) => a[n % a.length]).join("").replace(/(.{4})(.{4})/, "$1-$2-"); };
function abrir(id) {
  const u = us.find((x) => x.id === id), dlg = $("#dialogo"); dlg.className = ""; dlg._html = null;
  pinta(dlg, h`<form><h2>${u ? "Editar cuenta" : "Nueva cuenta"}</h2><label>Nombre de la persona<input name="nombre" value="${u?.nombre}" required></label><label>Usuario<input name="usuario" value="${u?.usuario}" autocapitalize="none" autocomplete="off" required placeholder="sin espacios, o un correo"></label>
    <label>${u ? "Contraseña nueva (vacía: no cambia)" : "Contraseña"}<input name="clave" autocomplete="new-password" minlength="8" ${u ? "" : "required"} value="${u ? "" : azar()}"></label>${u ? h`<div><button type="button" data-azar>Generar una</button></div>` : h`<p class="suave">Cópiela y désela en persona o por un mensaje privado. Después no se puede ver.</p>`}
    <label>Tipo<select name="rol"><option value="liga" ${u?.rol === "liga" ? "selected" : ""}>Encargado de liga</option><option value="dueno" ${u?.rol === "dueno" ? "selected" : ""}>Dueño: acceso a todo</option></select></label>
    <div data-ligas ${u?.rol === "dueno" ? "hidden" : ""}><h3 style="margin-bottom:8px">Ligas que maneja</h3>${ligas.length ? ligas.map((l) => h`<label class="lado"><input type="checkbox" name="liga" value="${l.id}" ${u?.ligas.includes(l.id) ? "checked" : ""}>${l.nombre}</label>`) : h`<p class="suave">Primero cree la liga y luego asígnela aquí.</p>`}</div>
    ${u ? h`<label class="lado"><input type="checkbox" name="activo" ${u.activo ? "checked" : ""}>Puede entrar</label>` : ""}<div class="fila"><button class="fuerte">Guardar</button><button type="button" data-cerrar>Cancelar</button></div></form>`);
  dlg.showModal();
  const f = $("form", dlg);
  f.rol.onchange = () => { $("[data-ligas]", f).hidden = f.rol.value === "dueno"; };
  if ($("[data-azar]", f)) $("[data-azar]", f).onclick = () => { f.clave.value = azar(); f.clave.select(); };
  f.onsubmit = async (e) => {
    e.preventDefault(); e.stopPropagation();
    const d = { nombre: f.nombre.value, usuario: f.usuario.value, rol: f.rol.value, ligas: $$("[name=liga]:checked", f).map((i) => +i.value) };
    if (f.clave.value) d.clave = f.clave.value;
    if (u) d.activo = f.activo.checked;
    if (await hacer(() => api("usuarios" + (u ? "/" + u.id : ""), u ? "PUT" : "POST", d), "Cuenta guardada")) { dlg.close(); vistaUsuarios($("#vista")); }
  };
}
export function vistaCuenta(caja) {
  pinta(caja, h`<form class="panel" id="f-clave" style="max-width:420px"><h2>Cambiar mi contraseña</h2><p class="suave">${E.yo.nombre}, usuario ${E.yo.usuario}</p><label>Contraseña actual<input type="password" name="actual" autocomplete="current-password" required></label><label>Contraseña nueva (8 o más)<input type="password" name="nueva" autocomplete="new-password" minlength="8" required></label><div><button class="fuerte">Cambiar</button></div></form>`);
  $("#f-clave").onsubmit = async (e) => { e.preventDefault(); e.stopPropagation(); if (await hacer(() => api("mi-clave", "POST", Object.fromEntries(new FormData(e.target))))) { avisar("Listo. Entre de nuevo con la contraseña nueva"); setTimeout(() => location.reload(), 1500); } };
}
document.addEventListener("click", (e) => { const b = e.target.closest("[data-usuario]"); if (b) abrir(+b.dataset.usuario); });
document.addEventListener("click", async (e) => { const b = e.target.closest("[data-quita-pc]"); if (b && confirm("¿Quitar esa PC? Dejará de sincronizarse hasta que vuelva a entrar.") && await hacer(() => api("dispositivos/" + b.dataset.quitaPc, "DELETE"))) vistaUsuarios($("#vista")); });
