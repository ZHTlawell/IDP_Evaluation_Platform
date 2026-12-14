import logging
from app.core.settings import WORKSPACE


def configure_logging(level: str = "INFO") -> None:
    target = WORKSPACE / "logs"
    target.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(target / "backend.log", encoding="utf-8")],
        force=True,
    )
