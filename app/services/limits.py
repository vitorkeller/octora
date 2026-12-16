"""Limites de uso do servidor: rate limit por IP, vagas de download simultâneo e duração máxima do vídeo.

Tudo aqui é independente do FastAPI (testável sem subir a aplicação) e vive na memória do processo: com mais de
um worker/instância cada processo teria o seu próprio contador (ver "Limitações conhecidas" no README).
"""

import threading
import time
from collections import deque
from collections.abc import Callable

from app.config import MAX_VIDEO_DURATION_SECONDS


class MediaLimitError(ValueError):
    """A mídia passa de um limite do servidor (ex.: duração).

    É uma exceção própria porque tentar outro formato ou outra fonte não adianta: o download deve parar na hora
    e o motivo ser mostrado ao usuário, em vez de cair no diagnóstico genérico de "falha de rede/extrator".
    """


def check_duration(info: dict | None, max_seconds: int = MAX_VIDEO_DURATION_SECONDS) -> None:
    """Levanta MediaLimitError se a duração conhecida passar do limite (duração desconhecida não bloqueia)."""
    try:
        duration = float((info or {}).get("duration"))
    except (TypeError, ValueError):
        return
    if duration > max_seconds:
        raise MediaLimitError(
            f"O vídeo dura {int(duration)} s e o limite deste servidor é {max_seconds} s ({max_seconds // 3600} h)."
        )


class RateLimiter:
    """Janela deslizante: no máximo `max_requests` por chave (IP) dentro de `window_seconds`."""

    _SWEEP_EVERY = 256  # a cada N chamadas, descarta chaves antigas para a tabela não crescer sem limite

    def __init__(self, max_requests: int, window_seconds: float, clock: Callable[[], float] = time.monotonic):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._calls = 0
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        """Registra um acesso e diz se ele cabe no limite (acessos recusados não contam)."""
        now = self._clock()
        with self._lock:
            self._calls += 1
            if self._calls % self._SWEEP_EVERY == 0:
                self._sweep(now)
            hits = self._hits.setdefault(key, deque())
            self._drop_expired(hits, now)
            if len(hits) >= self.max_requests:
                return False
            hits.append(now)
            return True

    def _drop_expired(self, hits: deque[float], now: float) -> None:
        while hits and hits[0] <= now - self.window_seconds:
            hits.popleft()

    def _sweep(self, now: float) -> None:
        for key in list(self._hits):
            self._drop_expired(self._hits[key], now)
            if not self._hits[key]:
                del self._hits[key]

    def reset(self) -> None:
        """Esquece todo o histórico (usado pelos testes)."""
        with self._lock:
            self._hits.clear()


class SlotLease:
    """Uma vaga de download em uso. `release()` pode ser chamada várias vezes (de threads diferentes)."""

    def __init__(self, semaphore: threading.BoundedSemaphore):
        self._semaphore = semaphore
        self._lock = threading.Lock()
        self._released = False

    def release(self) -> None:
        """Devolve a vaga. Idempotente: pode ser chamada por caminhos de limpeza diferentes sem liberar duas vezes."""
        with self._lock:
            if self._released:
                return
            self._released = True
        self._semaphore.release()


class DownloadSlots:
    """Controla quantos downloads rodam ao mesmo tempo.

    Quem pega uma vaga SEMPRE precisa devolvê-la, mesmo que algo falhe no caminho: por isso `acquire()` devolve um
    `SlotLease` idempotente, que a thread de trabalho e o gerador do stream podem liberar sem risco de duplicar.
    """

    def __init__(self, size: int):
        self._semaphore = threading.BoundedSemaphore(size)
        self.size = size

    def acquire(self) -> SlotLease | None:
        """Pega uma vaga sem esperar (não bloqueia o event loop). Devolve None se todas estiverem ocupadas."""
        if not self._semaphore.acquire(blocking=False):
            return None
        return SlotLease(self._semaphore)

    @property
    def free(self) -> int:
        """Vagas livres agora (diagnóstico e testes)."""
        return self._semaphore._value  # noqa: SLF001 (só para testes/diagnóstico)
