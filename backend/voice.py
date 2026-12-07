"""Speech-to-text with OpenAI Whisper."""
import io

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()
client = OpenAI(timeout=60)

# Words customers often say, so Whisper spells them correctly
HINT = ("ShopEase customer support. Add to cart, remove from cart, view my cart, power bank, "
        "wireless earbuds, smart watch, order ORD1001, tracking, refund, return policy.")


def speech_to_text(audio_bytes: bytes, filename: str = "voice.wav") -> str:
    audio = io.BytesIO(audio_bytes)
    audio.name = filename                     # Whisper needs a file name with extension
    result = client.audio.transcriptions.create(
        model="whisper-1",
        file=audio,
        language="en",      # always write the text in English (no Hindi/Tamil script)
        prompt=HINT,        # helps Whisper spell shop words correctly
    )
    return result.text.strip()
