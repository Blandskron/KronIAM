"""Gunicorn hooks run only in HTTP workers, never during migrations or tests."""

import threading


def post_worker_init(worker):
    from users.ollama_integrations import resume_interrupted_pulls

    threading.Thread(target=resume_interrupted_pulls, name="ollama-recovery", daemon=True).start()
