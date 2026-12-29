"""Adaptador del puerto Notificador: notificaciones de escritorio."""
import subprocess
import threading

from ..dominio.politica import Nivel
from ..dominio.vigilancia import Suceso


class NotificadorEscritorio:
    def avisar(self, suceso: Suceso) -> None:
        threading.Thread(target=self._enviar, args=(suceso,), daemon=True).start()

    @staticmethod
    def _enviar(suceso: Suceso) -> None:
        urgencia = "critical" if suceso.nivel is Nivel.CRITICO else "normal"
        try:
            subprocess.run(["notify-send", "-a", "piMonitor", "-u", urgencia, "Raspberry Pi", suceso.texto],
                           timeout=5, capture_output=True)
        except (OSError, subprocess.SubprocessError):
            pass  # sin escritorio, el suceso queda igualmente en el panel
