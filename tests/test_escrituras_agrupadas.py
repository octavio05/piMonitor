"""Histórico: escrituras agrupadas para no desgastar la tarjeta SD, sin perder muestras."""
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

from pimonitor.infraestructura.sqlite import BaseSQLite, MedicionesSQLite

from .test_dominio import medir

CADA = 60


class PruebasEscrituras(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.ruta = Path(carpeta.name) / "prueba.db"
        self.base = BaseSQLite(self.ruta)
        self.ahora = 5000.0
        parche = patch("pimonitor.infraestructura.sqlite.time", Mock(monotonic=lambda: self.ahora))
        parche.start()
        self.addCleanup(parche.stop)
        self.mediciones = MedicionesSQLite(self.base, CADA)

    def ejecutar(self, sql):
        with closing(sqlite3.connect(self.ruta)) as b, b:
            return b.execute(sql).fetchall()

    def en_disco(self):
        return [t for t, in self.ejecutar("SELECT t FROM muestras ORDER BY t")]

    def test_sin_agrupar_cada_muestra_se_escribe_al_momento(self):
        mediciones = MedicionesSQLite(self.base)  # así se crea en modo SSH
        for t in (1, 2, 3):
            mediciones.guardar(medir(t))
            self.assertEqual(self.en_disco(), list(range(1, t + 1)))

    def test_escribe_una_vez_por_minuto_y_no_pierde_muestras(self):
        with patch.object(self.base, "abrir", wraps=self.base.abrir) as abrir:
            for i in range(1, 121):  # diez minutos, una muestra cada 5 s
                self.ahora += 5
                self.mediciones.guardar(medir(i))
                self.assertEqual(abrir.call_count, i // 12)
        self.assertEqual(self.en_disco(), list(range(1, 121)))

    def test_limite_exacto_del_intervalo(self):
        self.ahora += CADA - 0.01
        self.mediciones.guardar(medir(1))
        self.assertEqual(self.en_disco(), [])
        self.ahora += 0.01
        self.mediciones.guardar(medir(2))
        self.assertEqual(self.en_disco(), [1, 2])

    def test_agrupadas_guardan_los_mismos_datos_que_inmediatas(self):
        muestras = [medir(t, temperatura=50 + t, encendida=t) for t in range(1, 6)]
        for m in muestras:
            self.mediciones.guardar(m)
        self.mediciones.volcar()
        agrupadas = self.ejecutar("SELECT * FROM muestras ORDER BY t")
        self.ejecutar("DELETE FROM muestras")
        for m in muestras:
            MedicionesSQLite(self.base).guardar(m)
        self.assertEqual(agrupadas, self.ejecutar("SELECT * FROM muestras ORDER BY t"))
        self.assertEqual(len(agrupadas), 5)

    def test_consultar_incluye_lo_pendiente(self):
        self.mediciones.guardar(medir(10))
        self.mediciones.guardar(medir(11))
        self.assertEqual(self.en_disco(), [])
        self.assertEqual([f[0] for f in self.mediciones.resumir(0, 100, 1).filas], [10, 11])

    def test_el_ultimo_arranque_incluye_lo_pendiente(self):
        self.assertIsNone(self.mediciones.ultimo_arranque())
        self.mediciones.guardar(medir(1500, encendida=1000))
        self.assertEqual(self.mediciones.ultimo_arranque(), 500)

    def test_la_limpieza_alcanza_lo_pendiente(self):
        for t in (10, 20, 30):
            self.mediciones.guardar(medir(t))
        self.mediciones.borrar_anteriores(20)
        self.assertEqual(self.en_disco(), [20, 30])

    def test_volcar_sin_pendientes_no_abre_la_base(self):
        with patch.object(self.base, "abrir") as abrir:
            self.mediciones.volcar()
        abrir.assert_not_called()

    def test_si_no_puede_abrir_la_base_conserva_y_reintenta(self):
        self.mediciones.guardar(medir(1))
        self.ahora += CADA
        with patch.object(self.base, "abrir", side_effect=sqlite3.OperationalError("disco lleno")):
            with self.assertRaises(sqlite3.OperationalError):
                self.mediciones.guardar(medir(2))
        self.mediciones.guardar(medir(3))  # reintenta sin esperar otro minuto
        self.assertEqual(self.en_disco(), [1, 2, 3])

    def test_si_falla_a_medias_no_deja_nada_a_medias(self):
        self.ejecutar("CREATE TRIGGER falla BEFORE INSERT ON muestras WHEN NEW.t = 3 "
                      "BEGIN SELECT RAISE(ABORT, 'fallo simulado'); END")
        for t in range(1, 6):
            self.mediciones.guardar(medir(t))
        with self.assertRaises(sqlite3.Error):
            self.mediciones.volcar()
        self.assertEqual(self.en_disco(), [])
        self.ejecutar("DROP TRIGGER falla")
        self.mediciones.volcar()
        self.assertEqual(self.en_disco(), [1, 2, 3, 4, 5])

    def test_una_muestra_que_llega_durante_una_escritura_no_se_pierde(self):
        hilos = []
        guardar = self.mediciones.guardar

        class LlegaOtraAlTerminar(sqlite3.Connection):
            """Al cerrar, ya se ha escrito lo pendiente, pero aún no se ha olvidado."""
            def close(self):
                if not hilos:
                    hilos.append(threading.Thread(target=guardar, args=(medir(2),)))
                    hilos[0].start()
                    hilos[0].join(0.1)  # tiempo de sobra para colarse si no hubiera cerrojo
                super().close()

        self.mediciones.guardar(medir(1))
        with patch.object(self.base, "abrir",
                          lambda: sqlite3.connect(self.ruta, factory=LlegaOtraAlTerminar)):
            self.mediciones.volcar()
            hilos[0].join(30)
        self.mediciones.volcar()
        self.assertEqual(self.en_disco(), [1, 2])

    def test_guardados_y_consultas_simultaneos(self):
        errores, salida = [], threading.Barrier(5)

        def en_hilo(tarea):
            try:
                salida.wait(30)
                tarea()
            except Exception as e:
                errores.append(e)

        def guardar(desde):
            for t in range(desde, desde + 100):
                self.mediciones.guardar(medir(t))

        def consultar():
            vistas = 0
            for _ in range(10):
                filas = len(self.mediciones.resumir(0, 1000, 1).filas)
                self.assertGreaterEqual(filas, vistas)
                vistas = filas

        tareas = [lambda d=d: guardar(d) for d in (0, 100, 200)] + [consultar] * 2
        hilos = [threading.Thread(target=en_hilo, args=(t,)) for t in tareas]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join(60)
        self.assertEqual(errores, [])
        self.mediciones.volcar()
        self.assertEqual(self.en_disco(), list(range(300)))


if __name__ == "__main__":
    unittest.main()
