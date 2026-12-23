// Elegir la voz oyéndola. Las muestras suenan aquí, no al aire.
import { h, $, $$, pinta, api } from "/web/comun.js";
import { E, hacer, avisar } from "./app.js";

let D = null, elegida = "", sonando = null;
export async function vistaVoz(caja) {
  pinta(caja, h`<p class="suave">Buscando voces…</p>`);
  D = await hacer(() => api("voz")); if (!D) return pinta(caja, h`<section class="panel" style="max-width:520px"><p>No pude traer las voces. Hace falta internet.</p><div><button data-ir="voz">Intentar de nuevo</button></div></section>`);
  elegida = D.actual;
  const fila = (v) => h`<li><label class="lado crece"><input type="radio" name="voz" value="${v.id}" style="width:18px;height:18px;padding:0" ${v.id === elegida ? "checked" : ""}><span>${v.nombre}${v.id === D.actual ? h` <span class="suave">(en uso)</span>` : ""}<br><small class="suave">${v.detalle}</small></span></label><button type="button" data-oir="${v.id}">Escuchar</button></li>`;
  const g = (n) => D.voces.filter((v) => v.grupo === n);
  pinta(caja, h`<form class="dos" id="f-voz"><section class="panel"><h2>Voz del narrador</h2><p class="suave">Oiga varias y quédese con la que más le guste. La muestra suena aquí, no sale al aire.</p><ul class="lista">${g("Recomendadas").map(fila)}</ul><details ${g("Otras").some((v) => v.id === elegida) ? "open" : ""}><summary>Más voces (${g("Otras").length})</summary><ul class="lista">${g("Otras").map(fila)}</ul></details></section>
    <section class="panel" style="position:sticky;top:70px"><h2>Voz de los anuncios</h2><label><span>Lee los comerciales</span><select name="anuncios"><option value="igual">La misma del narrador</option>${D.voces.map((v) => h`<option value="${v.id}" ${v.id === D.anuncios ? "selected" : ""}>${v.nombre} (${v.detalle})</option>`)}</select></label><div><button type="button" data-oir="" data-anuncio="1">Escuchar</button></div><h2>Ajuste fino</h2><label><span>Ritmo: <output>${D.ritmo}</output>%</span><input type="range" name="ritmo" min="-20" max="30" value="${D.ritmo}"></label><label><span>Tono: <output>${D.tono}</output> (menos es más grave)</span><input type="range" name="tono" min="-20" max="20" value="${D.tono}"></label><p class="suave chico">Mover mucho el tono la vuelve artificial. Guarde para oír el cambio.</p><div class="fila"><button class="fuerte">Guardar voces</button></div></section></form>`);
}
function parar() { if (!sonando) return; sonando.audio.pause(); URL.revokeObjectURL(sonando.audio.src); sonando.boton.textContent = "Escuchar"; sonando = null; }
async function oir(b) {
  const misma = sonando?.boton === b; parar(); if (misma) return;
  b.disabled = true; b.textContent = "Preparando…";
  const r = await hacer(async () => { const f = $("#f-voz"), an = b.dataset.anuncio, v = an ? (f.anuncios.value === "igual" ? f.voz.value : f.anuncios.value) : b.dataset.oir; const x = await fetch("/api/voz/muestra?voz=" + encodeURIComponent(v) + (an ? "&anuncio=1" : "")); if (!x.ok) throw new Error((await x.json()).detail); return x.blob(); });
  b.disabled = false; b.textContent = "Escuchar"; if (!r) return;
  parar(); const audio = new Audio(URL.createObjectURL(r)); sonando = { audio, boton: b }; b.textContent = "Parar"; audio.onended = parar; audio.play().catch(() => { parar(); avisar("El navegador no dejó sonar la muestra", "error"); });
}
document.addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b) return; if (b.dataset.oir !== undefined) oir(b); else if (b.dataset.ir) parar(); });
document.addEventListener("input", (e) => { if (e.target.closest("#f-voz") && e.target.type === "range") $("output", e.target.parentElement).textContent = e.target.value; });
document.addEventListener("submit", async (e) => {
  if (e.target.id !== "f-voz") return; e.preventDefault(); const f = e.target;
  if (await hacer(() => api("voz", "PUT", { voz: f.voz.value, anuncios: f.anuncios.value, ritmo: +f.ritmo.value, tono: +f.tono.value }), "Voces guardadas")) { E.entorno.voz = "edge · " + f.voz.value; vistaVoz($("#vista")); }
});
