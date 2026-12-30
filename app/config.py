import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    PROJECT_NAME: str = "e-Invoice Compliance Pipeline API"
    VERSION: str = "0.1.0"
    HOST: str = os.getenv("FASTAPI_HOST", "0.0.0.0")
    FASTAPI_PORT: int = int(os.getenv("FASTAPI_PORT", "8123"))
    API_PREFIX: str = os.getenv("API_PREFIX", "/api").rstrip("/")

    # Database & Persistence (PostgreSQL / RDS)
    POSTGRES_HOST: str = os.getenv("POSTGRES_HOST", "127.0.0.1")
    POSTGRES_PORT: int = int(os.getenv("POSTGRES_PORT", "5432"))
    POSTGRES_DB: str = os.getenv("POSTGRES_DB", "einvoice")
    POSTGRES_USER: str = os.getenv("POSTGRES_USER", "einvoice")
    POSTGRES_PASSWORD: str = os.getenv("POSTGRES_PASSWORD", "change_me_strong_password")

    DATABASE_URL: str = os.getenv(
        "DATABASE_URL",
        f"postgres://{POSTGRES_USER}:{POSTGRES_PASSWORD}@{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}",
    )

    # Multimodal Vision LLM (ModelArts MaaS default: deepseek-v4.1-flash)
    VISION_MODEL_NAME: str = os.getenv("VISION_MODEL_NAME", "deepseek-v4.1-flash")
    VISION_MODEL_BASE_URL: str = os.getenv(
        "VISION_MODEL_BASE_URL", "https://api.modelarts-maas.com/plan/v2"
    )
    VISION_MODEL_API_KEY: str = os.getenv(
        "VISION_MODEL_API_KEY", os.getenv("MODEL_API_KEY", "")
    )
    VISION_MODEL_MAX_TOKENS: int = int(os.getenv("VISION_MODEL_MAX_TOKENS", "32768"))
    OCR_CONFIDENCE_THRESHOLD: float = float(
        os.getenv("OCR_CONFIDENCE_THRESHOLD", "0.85")
    )

    # Storage (local fallback + optional Huawei Cloud OBS)
    STORAGE_DIR: str = os.getenv("STORAGE_DIR", "storage")
    SAMPLES_DIR: str = os.getenv("SAMPLES_DIR", "samples")
    OBS_ENDPOINT: str = os.getenv(
        "OBS_ENDPOINT", "https://obs.cn-southwest-2.myhuaweicloud.com"
    )
    OBS_BUCKET: str = os.getenv("OBS_BUCKET", "")
    OBS_AK: str = os.getenv(
        "OBS_AK", os.getenv("HW_ACCESS_KEY", os.getenv("HUAWEICLOUD_SDK_AK", ""))
    )
    OBS_SK: str = os.getenv(
        "OBS_SK", os.getenv("HW_SECRET_KEY", os.getenv("HUAWEICLOUD_SDK_SK", ""))
    )

    # IAM AK/SK (shared with Terraform / OBS) — used to SigV4-sign AgentArts gateway calls.
    # In the gateway (`authorizer_type=iam`) path, the runtime signs requests with these.
    HW_ACCESS_KEY: str = os.getenv(
        "HW_ACCESS_KEY", os.getenv("HUAWEICLOUD_SDK_AK", os.getenv("CLOUD_SDK_AK", ""))
    )
    HW_SECRET_KEY: str = os.getenv(
        "HW_SECRET_KEY", os.getenv("HUAWEICLOUD_SDK_SK", os.getenv("CLOUD_SDK_SK", ""))
    )

    # AgentArts Settings
    AGENTARTS_REGION: str = os.getenv("AGENTARTS_REGION", "cn-southwest-2")
    AGENTARTS_GATEWAY_NAME: str = os.getenv(
        "AGENTARTS_GATEWAY_NAME", "aa-einvoice-gateway"
    )
    AGENTARTS_GATEWAY_URL: str = os.getenv("AGENTARTS_GATEWAY_URL", "")
    # MCP invocation details for the IAM-signed gateway `tools/call`
    AGENTARTS_GATEWAY_SUBMIT_TOOL: str = os.getenv(
        "AGENTARTS_GATEWAY_SUBMIT_TOOL", "submitEinvoice"
    )
    AGENTARTS_MCP_SESSION_ID: str = os.getenv("AGENTARTS_MCP_SESSION_ID", "")
    AGENTARTS_MCP_PROTOCOL_VERSION: str = os.getenv(
        "AGENTARTS_MCP_PROTOCOL_VERSION", "2025-03-26"
    )

    # Mock Tax Service
    TAX_GATEWAY_MODE: str = os.getenv("TAX_GATEWAY_MODE", "direct")
    MOCK_TAX_URL: str = os.getenv("MOCK_TAX_URL", "http://127.0.0.1:8005").rstrip("/")


settings = Settings()
