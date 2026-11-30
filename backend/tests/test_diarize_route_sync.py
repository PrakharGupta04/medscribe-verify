import inspect
from backend.app.api.routes.consultations import diarize_consultation_audio


def test_diarize_consultation_audio_is_sync():
    """
    diarize_consultation_audio must be a synchronous function (plain def, not async def)
    so that FastAPI runs it in the thread pool instead of blocking the main event loop.
    """
    assert not inspect.iscoroutinefunction(diarize_consultation_audio), (
        "diarize_consultation_audio is a coroutine function (async def); "
        "it should be a plain def synchronous function to be dispatched to a worker thread."
    )
