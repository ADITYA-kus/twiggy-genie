from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")
    database_url: str
    public_origin: str = "http://127.0.0.1:8010"
    web_dir: Path = ROOT / "web" / "out"
    allowed_mcp_origins: str = ""
    local_commerce_role: bool = False
    mcp_internal_url: str = ""
    genie_model: str = ""
    genie_api_key: SecretStr = SecretStr("")
    genie_base_url: str = "https://api.openai.com/v1"

    @property
    def db_url(self) -> str:
        return self.database_url.replace("postgresql://", "postgresql+asyncpg://", 1)


settings = Settings()
