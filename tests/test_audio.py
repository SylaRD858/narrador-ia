"""El intercom nunca sale al aire, el invitado no se oye a sí mismo y la IA cede el paso."""
import asyncio
import time

import numpy as np
import pytest

from narrador.audio.dispositivos import validar_perfil
from narrador.audio.dsp import BLOQUE, FS, DetectorVoz, Eco, Limitador, rms_db
from narrador.audio.motor import AIRE, INTERCOM, MotorAudio, tono
from narrador.cerebro.turnos import Item

RUIDO = np.random.default_rng(1)


def voz(seg, nivel=0.3):
    """Algo parecido a una voz: armónicos con sílabas."""
    t = np.arange(int(FS * seg)) / FS
    x = sum(np.sin(2 * np.pi * 140 * k * t) / k for k in range(1, 20)) * (0.55 + 0.45 * np.sin(2 * np.pi * 4 * t))
    return (nivel * x / np.max(np.abs(x))).astype(np.float32)


def bloques(x):
    return [x[i:i + BLOQUE] for i in range(0, len(x) - BLOQUE + 1, BLOQUE)]


def test_intercom_nunca_va_al_aire():
    m = MotorAudio()
    m.reproducir(INTERCOM, tono(1))
    m.ptt_abrir("director")
    aire, inter, retorno = [], [], []
    for b in bloques(voz(1)):
        m.recibir_director(b)
        aire.append(m.mezclar_aire()); inter.append(m.mezclar_intercom()); retorno.append(m.mezclar_retorno())
    assert not np.any(np.concatenate(aire)) and not np.any(np.concatenate(retorno))
    assert np.max(np.abs(np.concatenate(inter))) > 0.1


def test_director_al_aire_solo_con_ptt_aire():
    m = MotorAudio()
    def pasa():
        s = []
        for b in bloques(voz(0.5)):
            m.recibir_director(b); s.append(m.mezclar_aire())
        return float(np.max(np.abs(np.concatenate(s))))
    assert pasa() == 0
    m.ptt_abrir("aire"); assert pasa() > 0.05
    m.ptt_cerrar(); m.mezclar_aire(); assert pasa() == 0


def test_mix_minus_el_invitado_no_se_oye():
    m = MotorAudio()
    s = []
    for b in bloques(voz(0.5)):
        m.recibir_humano(b); m.mezclar_aire(); s.append(m.mezclar_retorno())
    assert not np.any(np.concatenate(s))


def test_ducking_cuando_habla_el_humano():
    m = MotorAudio()
    m.aj["eco"] = False
    m.reproducir(AIRE, np.tile(voz(1), 4))
    solo = np.concatenate([m.mezclar_aire() for _ in range(100)])
    juntos = []
    for b in bloques(voz(1.5, 0.4)):
        m.recibir_humano(b); juntos.append(m.mezclar_aire())
    assert m.humano.hablando and rms_db(np.concatenate(juntos[60:])) < rms_db(solo[4800:]) - 6


def test_limitador_techo():
    l = Limitador(-1.5)
    s = np.concatenate([l.procesar(b) for b in bloques(RUIDO.normal(0, 0.8, FS).astype(np.float32))])
    assert np.max(np.abs(s)) <= 10 ** (-1.5 / 20) + 1e-6


def test_eco_se_reduce():
    ref = (RUIDO.normal(0, 0.1, FS * 6) * (0.6 + 0.4 * np.sin(np.arange(FS * 6) / 9000))).astype(np.float32)
    sala = np.zeros(4000); sala[600] = 0.5; sala[1500] = -0.25; sala[3300] = 0.1
    mic = np.convolve(ref, sala)[:len(ref)].astype(np.float32)
    e = Eco()
    sale = np.concatenate([e.procesar(m, r) for m, r in zip(bloques(mic), bloques(ref))])
    assert rms_db(sale[-FS:]) < rms_db(mic[-FS:]) - 12


def test_vad_con_bulla_de_estadio():
    v = DetectorVoz()
    v._vad = None
    bulla = RUIDO.normal(0, 0.02, FS * 8).astype(np.float32)
    assert not any([v.procesar(b) for b in bloques(bulla)][200:])
    con_voz = bulla[:FS] + voz(1, 0.4)
    assert any(v.procesar(b) for b in bloques(con_voz))


def test_perfiles_peligrosos():
    assert any(e.startswith("GRAVE") for e in validar_perfil({"aire_salida": "CABLE Input", "intercom_salida": "CABLE Input"}))
    assert any(e.startswith("GRAVE") for e in validar_perfil({"aire_salida": "CABLE Input", "intercom_salida": "BlackHole 2ch"}))
    assert validar_perfil({"aire_salida": "CABLE Input", "intercom_salida": "Audífonos"}) == []


def test_desvanecido_al_cortar():
    m = MotorAudio()
    m.reproducir(AIRE, voz(2)); m.mezclar_aire(); m.detener(AIRE)
    for _ in range(12):
        m.mezclar_aire()
    assert m.restante(AIRE) == 0


# ── turnos con motor simulado en tiempo real ──
def en_vivo(app, guion, seg):
    async def m():
        app.motor.activo = True
        app.motor.aj["eco"] = False
        app.turnos.iniciar()
        t = asyncio.create_task(guion())
        fin = time.monotonic() + seg
        while time.monotonic() < fin:
            app.motor.mezclar_aire(); app.motor.mezclar_intercom()
            await asyncio.sleep(0.009)
        await t
        await app.turnos.parar()
    asyncio.run(m())
    return [f["texto"] for f in app.db.todos("SELECT texto FROM narracion_log WHERE canal='aire' ORDER BY id")]


def test_no_pisa_al_humano_y_luego_habla(app):
    async def guion():
        app.motor.humano.hablando = True
        app.turnos.aire("Relleno largo de prueba", "relleno")
        app.turnos.aire("¡Jonrón!", "jugada")
        await asyncio.sleep(0.6)
        assert app.turnos.actual is None
        app.motor.humano.hablando = False
        app.motor.humano.ultimo = time.monotonic()
    assert en_vivo(app, guion, 2.5)[0] == "¡Jonrón!"


def test_cede_el_turno_si_el_humano_sigue(app):
    async def guion():
        app.turnos.aire("uno dos tres " * 20, "relleno")
        await asyncio.sleep(0.4)
        assert app.turnos.actual
        app.motor.humano.hablando = True
        await asyncio.sleep(1.7)
        assert app.turnos.actual is None
    en_vivo(app, guion, 2.4)


def test_jugada_interrumpe_relleno(app):
    async def guion():
        app.turnos.aire("uno dos tres " * 20, "relleno")
        await asyncio.sleep(0.3)
        app.turnos.aire("¡Jonrón!", "jugada")
    assert en_vivo(app, guion, 1.2) == ["uno dos tres " * 20, "¡Jonrón!"]


def test_en_comercial_solo_sale_el_comercial(app):
    t = app.turnos
    t.papel_aire = "comercial"
    assert not t.puede(Item("x", "jugada")) and t.puede(Item("x", "comercial"))
    t.papel_aire = "juego"; t.modo = "humano"
    assert not t.puede(Item("x", "relleno")) and t.puede(Item("x", "directo"))


def test_voz_por_frases_y_cabina():
    from narrador.audio import tts
    assert tts.frases("¡Se va, se va... y se fue! ¡Jonrón de Luis Mateo! Van 3 a 2.") == ["¡Se va, se va... y se fue!", "¡Jonrón de Luis Mateo! Van 3 a 2."]
    x = voz(1, 0.5)
    y = tts.cabina(x)
    assert len(y) == len(x) and np.max(np.abs(y)) <= 0.701 and np.isfinite(y).all()
    unido = tts._unir([x, x], ["¡Hola!", "Fin."])
    assert len(unido) == 2 * len(x) + int(FS * 0.13)


def test_pedidos_al_servicio_de_voz(tmp_path, monkeypatch):
    """Cada frase pide su propio ritmo y tono, y la muestra no cambia la voz en uso."""
    import io
    import edge_tts
    import soundfile
    from narrador import config
    from narrador.audio.tts import Voz
    pedidos = []

    class Falso:
        def __init__(self, texto, v, rate, pitch):
            pedidos.append((texto, v, rate, pitch))
        async def stream(self):
            b = io.BytesIO()
            soundfile.write(b, voz(0.5)[::2], 24000, format="WAV")
            yield {"type": "audio", "data": b.getvalue()}
    monkeypatch.setattr(edge_tts, "Communicate", Falso)
    monkeypatch.setattr(config, "TTS_PROVEEDOR", "edge")
    antes = config.TTS_VOZ
    x = asyncio.run(Voz(tmp_path).sintetizar("¡Muy buenas, mi gente querida! Vamos con la quinta entrada del juego.", "euforia", "es-DO-RamonaNeural"))
    assert len(pedidos) == 2 and {p[1] for p in pedidos} == {"es-DO-RamonaNeural"} and pedidos[0][2:] != pedidos[1][2:]
    assert all(p[2][0] in "+-" and p[3].endswith("Hz") for p in pedidos) and 0.9 * FS < len(x) < 1.3 * FS and config.TTS_VOZ == antes


def test_la_voz_se_pide_en_espanol():
    """edge-tts manda todo como inglés; sin esto «se va» sale «sava»."""
    from edge_tts import Communicate, communicate
    from narrador.audio import tts
    assert tts._hablar_espanol() and tts._hablar_espanol()
    for v, lengua in (("en-US-AndrewMultilingualNeural", "es-MX"), ("es-DO-EmilioNeural", "es-DO"), ("es-VE-SebastianNeural", "es-VE")):
        s = communicate.mkssml(Communicate("¡Se va!", v).tts_config, "¡Se va!")
        assert f"xml:lang='{lengua}'" in s and "en-US'" not in s.split("<voice")[0], s
    assert tts.REPETIDO.search("¡Se va, se va, se va... y se fue!") and not tts.REPETIDO.search("Base por bolas para Luis Mateo.")
    assert len(tts.frases(tts.MUESTRA, 60)) == 2


def test_si_rechazan_el_espanol_sigue_hablando(tmp_path, monkeypatch):
    import io
    import edge_tts
    import soundfile
    from narrador import config
    from narrador.audio import tts

    class Quisquilloso:
        def __init__(self, *a, **k): pass
        async def stream(self):
            if tts._espanol:
                raise edge_tts.exceptions.NoAudioReceived("x")
            b = io.BytesIO()
            soundfile.write(b, voz(0.5)[::2], 24000, format="WAV")
            yield {"type": "audio", "data": b.getvalue()}
    monkeypatch.setattr(edge_tts, "Communicate", Quisquilloso)
    monkeypatch.setattr(config, "TTS_PROVEEDOR", "edge")
    monkeypatch.setattr(tts, "_espanol", True)
    assert len(asyncio.run(tts.Voz(tmp_path).sintetizar("Hola, mi gente."))) > 1000 and tts._espanol is False


def test_los_anuncios_llevan_su_propia_voz(monkeypatch):
    from narrador import config
    from narrador.cerebro.turnos import Turnos
    pedidos = []

    class V:
        async def sintetizar(self, texto, emocion="normal", voz=""):
            pedidos.append((texto, voz))

    class M:
        def suena(self, canal): return True

    async def correr():
        t = Turnos.__new__(Turnos)
        t.voz, t.motor, t.cola, t.cola_intercom, t.actual, t._avisar = V(), M(), [], [], None, lambda: None
        monkeypatch.setattr(config, "VOZ_ANUNCIOS", "es-DO-RamonaNeural")
        t.aire("Ponche.", "jugada"); t.aire("Compre aquí.", "comercial")
        monkeypatch.setattr(config, "VOZ_ANUNCIOS", "igual")
        t.aire("Compre allá.", "comercial")
        await asyncio.gather(*(i.audio for i in t.cola))
    asyncio.run(correr())
    assert pedidos == [("Ponche.", ""), ("Compre aquí.", "es-DO-RamonaNeural"), ("Compre allá.", "")]
