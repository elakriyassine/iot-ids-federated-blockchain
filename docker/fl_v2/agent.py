"""Point d'entree d'un agent : python -m fl_v2.agent (AGENT=esp32|rpizero|rpi3|jetson|gateway)."""
from .runtime import main

if __name__ == "__main__":
    main("agent")
