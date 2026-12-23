from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Contract Intelligence Platform"
    database_url: str = "postgresql+psycopg://cip:cip@localhost:5432/cip"

    jwt_secret: str = "dev-only-insecure-secret-change-me-0123456789"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 8

    # Neo4j / GraphRAG
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "cip-neo4j-pass"
    neo4j_enabled: bool = True
    embedding_dim: int = 768

    # Google Gemini. Leave the key empty to run with the deterministic mock LLM.
    google_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_embedding_model: str = "gemini-embedding-001"
    llm_provider: str = "auto"  # auto | gemini | mock

    # Agents
    max_reflection_rounds: int = 2
    react_max_steps: int = 40

    cors_origins: str = "http://localhost:5173,http://localhost:3000"
    seed_on_startup: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
