"""Request and response shapes. FastAPI uses these to validate input and to build the Swagger docs."""
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

Aspect = Literal["1:1", "4:5", "3:4", "9:16", "16:9"]


class Credentials(BaseModel):
    email: str = Field(examples=["you@example.com"])
    password: str = Field(examples=["a-long-password"])


class User(BaseModel):
    id: str
    email: str
    role: Literal["user", "admin"]


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: User


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=12)


class AgentInfo(BaseModel):
    name: str
    title: str
    role: str


class Config(BaseModel):
    version: str
    allow_signup: bool
    max_references: int
    max_per_field: int
    max_upload_mb: int
    image_model: str
    review_model: str
    refine_model: str
    prompt_provider: str
    image_fields: Dict[str, str]
    agents: List[AgentInfo]
    edit_agents: List[AgentInfo]


class RunOptions(BaseModel):
    refine: bool = Field(True, description="Prompt agent uses Qwen. Off = fields are combined into a prompt.")
    review: bool = Field(True, description="Review agent checks the image with Gemini (uses quota).")
    retries: int = Field(0, ge=0, le=2, description="If the review fails, regenerate with the improved prompt up to this many times.")
    pause_after_prompt: bool = Field(True, description="Stop after the prompt agent so you can check/edit before the paid image step.")
    use_references: bool = True
    aspect_ratio: Optional[Aspect] = None
    prompt: Optional[str] = Field(None, max_length=4000, description="Skip Qwen and use this prompt.")


class ContinueRequest(BaseModel):
    prompt: Optional[str] = Field(None, max_length=4000, description="Edited prompt. Leave out to keep the agent's.")
    aspect_ratio: Optional[Aspect] = None
    use_references: Optional[bool] = None


class Step(BaseModel):
    position: int
    agent: str
    title: str
    status: Literal["running", "done", "failed", "skipped"]
    started_at: str
    finished_at: Optional[str]
    duration_ms: Optional[int]
    summary: str
    output: Dict[str, Any]
    error: Optional[str]


class Run(BaseModel):
    id: str
    brief_id: str
    status: Literal["queued", "running", "waiting", "done", "failed"]
    created_at: str
    updated_at: str
    error: Optional[str]
    options: Dict[str, Any]
    steps: List[Step]
    prompt: Optional[str]
    aspect_ratio: Optional[str]
    generation_ids: List[str]
    review: Optional[Dict[str, Any]]
    retries_used: int
    kind: Literal["generate", "edit"] = "generate"
    edit_instruction: Optional[str] = None
    source_generation_id: Optional[str] = None
    source_url: Optional[str] = None


class Reference(BaseModel):
    id: str
    position: int
    field: str
    note: str
    width: int
    height: int
    mime: str
    original_name: Optional[str]
    url: str


class Generation(BaseModel):
    id: str
    created_at: str
    model: str
    aspect_ratio: str
    prompt_used: str
    status: Literal["success", "failed"]
    duration_ms: int
    error: Optional[str]
    reference_count: int
    run_id: Optional[str]
    review: Optional[Dict[str, Any]]
    url: Optional[str]
    parent_id: Optional[str] = None
    edit_instruction: Optional[str] = None
    edit_references: List["Reference"] = []


class RunRef(BaseModel):
    id: str
    status: str


class Brief(BaseModel):
    id: str
    owner_email: str
    created_at: str
    updated_at: str
    original_prompt: str
    creative_direction: Dict[str, Any]
    refined_prompt: str
    refinement_model: str
    status: str
    references: List[Reference]
    generations: List[Generation]
    runs: List[RunRef]


class BriefPage(BaseModel):
    items: List[Brief]
    total: int


class BriefCreated(BaseModel):
    brief: Brief
    run: Run


class AdminUser(BaseModel):
    id: str
    email: str
    role: str
    created_at: str
    last_login_at: Optional[str]
    briefs: int
    generations: int


class AdminOverview(BaseModel):
    stats: Dict[str, int]
    users: List[AdminUser]


class Ok(BaseModel):
    ok: bool = True
