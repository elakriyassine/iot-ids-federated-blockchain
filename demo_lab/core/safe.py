"""
Guard of the console actions: no Python trace and no Streamlit exception on screen. An unexpected exception is
written to demo_lab/logs/console.log (ignored by git; the file is opened only when an error happens) and the console
stays usable. Streamlit control flow (st.rerun, st.stop, st.switch_page) derives from BaseException and passes through.
"""
import datetime
import traceback
from contextlib import contextmanager
from pathlib import Path

LOG_DIR = Path(__file__).resolve().parents[1] / "logs"
LOG_FILE = LOG_DIR / "console.log"


def log(where: str, ex: BaseException) -> None:
    try:
        LOG_DIR.mkdir(exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"--- {datetime.datetime.now().isoformat(timespec='seconds')} {where}\n"
                    + "".join(traceback.format_exception(type(ex), ex, ex.__traceback__)))
    except OSError:
        pass


@contextmanager
def guarded(where: str, notice: dict = None):
    """with guarded("p1.inject"): ... — an exception is logged; notice (a dict, e.g. a slot of st.session_state)
    receives a sober message."""
    try:
        yield
    except Exception as ex:          # noqa: BLE001 — the console must keep running
        log(where, ex)
        if notice is not None:
            notice["text"] = "Action interrompue ; la console reste prête."
