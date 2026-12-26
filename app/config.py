import os
from dotenv import load_dotenv

load_dotenv()

class Settings:
    # Load environment variables from .env file
    GROQ_API_KEY: str = os.getenv("GROQ_API_KEY")
    GROQ_MODEL = "openai/gpt-oss-120b"
    GROQ_FALLBACK_API_KEY: str = os.getenv("GROQ_FALLBACK_API_KEY")

    QDRANT_API_KEY: str = os.getenv("QDRANT_API_KEY")
    QDRANT_CLUSTER_ENDPOINT: str = os.getenv("QDRANT_CLUSTER_ENDPOINT")
    QDRANT_COLLECTION = "enterprise_rag"

    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY")



settings = Settings()
