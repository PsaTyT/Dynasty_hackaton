# ai_client.py — tochka vstraivaniya AI API (LLM)
# Ekspert po vnedreniyu II: realizujte analyze_requirement() cherez vash LLM/RAG.
# Drugie moduli menyat ne nuzhno — kontrakt vhoda/vyhoda opisаn nizhe.
from .config import AI_API_KEY, AI_BASE_URL, AI_MODEL  # noqa: F401


def ai_gotov() -> bool:
    """True, kogda AI_API_KEY zapolnen v .env."""
    return bool(AI_API_KEY)


def analyze_requirement(requirement_text: str, chunks: list[dict]) -> dict:
    """
    ZAGLUSHKA. Syuda ekspert po II vstavlyaet vyzov LLM.

    Vhod:
      requirement_text: str — tekst normativnogo trebovaniya
      chunks: list[dict] — fragmenty vnutrennego dokumenta:
          [{"text": "...", "source": "reglament.docx", "page_or_para": 3}, ...]

    Vyhod (slovar):
      {
        "matches": list,             # podhodyashchie fragmenty (iz chunks)
        "explanation": str,          # ob'yasnenie
        "problems": list[str],       # vozmozhnye problemy
        "status": str,               # predvaritelnyj status
        "recommendations": list[str] # rekomendacii
      }

    Sm. README, razdel «Kuda vstroit API II».
    """
    raise NotImplementedError(
        "AI API ne podklyuchen: realizujte analyze_requirement() i zadajte "
        "AI_API_KEY / AI_BASE_URL / AI_MODEL v .env"
    )
