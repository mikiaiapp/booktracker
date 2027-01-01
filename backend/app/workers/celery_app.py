from celery import Celery
from app.core.config import settings

celery_app = Celery(
    "booktracker",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    worker_concurrency=1,
    # Las esperas por cuota de IA pueden durar horas: que el broker no reentregue la tarea mientras tanto
    broker_transport_options={"visibility_timeout": 43200},
    broker_connection_retry_on_startup=True,
)


from celery.signals import worker_ready


@worker_ready.connect
def _retomar_cola(**_):
    """Tras reiniciar el worker (p. ej. un redespliegue) se retoman los análisis que estaban en marcha."""
    try:
        from app.workers.queue_manager import recover_all
        celery_app.control.purge()  # tareas sueltas de antes: las sustituye la recuperación
        from app.workers.queue_manager import _r
        _r().delete("unacked", "unacked_index")  # mensajes sin confirmar del worker anterior
        print(f"[WORKER] Análisis retomados tras el arranque: {recover_all()}")
    except Exception as e:
        print(f"[WORKER] No se pudo retomar la cola: {e}")
