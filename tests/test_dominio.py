import unittest
from dataclasses import replace

from pimonitor.dominio.inventario import Contenedor, Disco, Inventario, Servicio
from pimonitor.dominio.medicion import Lectura, Medicion
from pimonitor.dominio.politica import Nivel, Politica
from pimonitor.dominio.vigilancia import Vigilancia

BASE = Lectura(temperatura=60, carga=(1, 1, 1), encendida=1000, cpu_total=1000, cpu_inactiva=800,
               cpu_espera=100, ram_total=900, ram_disponible=300, swap_total=900, swap_libre=400,
               bytes_recibidos=0, bytes_enviados=0, energia=0)
POLITICA = Politica(discos=("/", "/usb"), servicios=("plex",), contenedores=("bot",),
                    fallos_conocidos=frozenset({"viejo.service"}))
SANO = Inventario((Disco("/", 29, 9, 67), Disco("/usb", 1400, 1200, 14)), (Servicio("plex", "active"),),
                  ("viejo.service",), (Contenedor("bot", "running"), Contenedor("otro", "exited")))


def medir(momento=1000, **cambios):
    return Medicion.desde(replace(BASE, **cambios), None, momento)


class PruebasMedicion(unittest.TestCase):
    def test_porcentajes_y_velocidades(self):
        despues = replace(BASE, encendida=1005, cpu_total=1100, cpu_inactiva=850, cpu_espera=120,
                          bytes_recibidos=10_000_000, bytes_enviados=5_000_000)
        m = Medicion.desde(despues, BASE, 0)
        self.assertEqual((m.cpu, m.espera, m.bajada, m.subida), (30, 20, 2, 1))

    def test_tras_un_reinicio_no_inventa_datos(self):
        m = Medicion.desde(replace(BASE, encendida=10), BASE, 0)
        self.assertEqual((m.cpu, m.bajada), (None, None))


class PruebasVigilancia(unittest.TestCase):
    def setUp(self):
        self.v = Vigilancia(POLITICA)

    def repetir(self, veces, **cambios):
        return [s for _ in range(veces) for s in self.v.anotar_medicion(medir(**cambios))]

    def test_un_pico_no_avisa(self):
        self.assertEqual(self.repetir(2, temperatura=78) + self.repetir(1), [])
        self.assertEqual(self.repetir(2, temperatura=78), [])

    def test_avisa_una_vez_y_se_resuelve_al_enfriarse(self):
        self.assertEqual([s.nivel for s in self.repetir(10, temperatura=76)], [Nivel.AVISO])
        self.assertEqual(self.repetir(10, temperatura=73), [])  # aún no ha bajado lo suficiente
        self.assertEqual([s.nivel for s in self.repetir(10, temperatura=70)], [Nivel.OK])
        self.assertEqual(self.v.abiertos, ())

    def test_detecta_reinicio(self):
        self.v.anotar_medicion(medir(momento=5000, encendida=4000))
        self.assertEqual(self.v.anotar_medicion(medir(momento=5005, encendida=4005)), [])
        sucesos = self.v.anotar_medicion(medir(momento=5100, encendida=20))
        self.assertIn("reiniciado", sucesos[0].texto)

    def test_sin_conexion(self):
        self.assertEqual(self.v.anotar_sin_conexion(10, 0), [])
        self.assertEqual(len(self.v.anotar_sin_conexion(31, 0)), 1)
        self.assertEqual(self.v.anotar_sin_conexion(41, 0), [])
        self.assertEqual([s.nivel for s in self.v.anotar_medicion(medir())], [Nivel.OK])

    def test_inventario(self):
        self.assertEqual(POLITICA.revisar_inventario(SANO), [])
        malo = Inventario(SANO.discos[:1], (Servicio("plex", "failed"),), ("plex.service", "nuevo.service"),
                          (Contenedor("bot", "exited"),))
        self.assertEqual({p.clave for p in POLITICA.revisar_inventario(malo)},
                         {"disco:/usb", "servicio:plex", "unidad:nuevo.service", "contenedor:bot"})
        self.assertEqual(self.v.anotar_inventario(malo, 0), [])
        self.assertEqual(len(self.v.anotar_inventario(malo, 0)), 4)


if __name__ == "__main__":
    unittest.main()
