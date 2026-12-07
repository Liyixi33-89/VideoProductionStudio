"""SQLAlchemy ORM：业务数据模型（与 docs/architecture.md §4 数据契约对齐）。

版本化实体采用「新建记录 + 旧记录标 superseded_by_id」，不覆盖历史。
"""

from __future__ import annotations

from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class VideoProject(Base):
    __tablename__ = "video_projects"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    source_text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String, default="DRAFTING")
    current_spec_version_id: Mapped[str | None] = mapped_column(String, nullable=True)
    budget_limit: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[str] = mapped_column(String)
    updated_at: Mapped[str] = mapped_column(String)

    runs: Mapped[list[WorkflowRun]] = relationship(back_populates="project")
    cost_entries: Mapped[list[CostLedger]] = relationship(back_populates="project")


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("video_projects.id"))
    kind: Mapped[str] = mapped_column(String)  # drama | manga
    spec_version_id: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    current_stage: Mapped[str] = mapped_column(String)
    checkpoint_ref: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String)
    updated_at: Mapped[str] = mapped_column(String)

    project: Mapped[VideoProject] = relationship(back_populates="runs")
    events: Mapped[list[WorkflowEvent]] = relationship(back_populates="run")
    cost_entries: Mapped[list[CostLedger]] = relationship(back_populates="run")


class WorkflowEvent(Base):
    __tablename__ = "workflow_events"
    __table_args__ = (
        UniqueConstraint("run_id", "idempotency_key", name="uq_event_run_idem"),
        Index("ix_event_run_created", "run_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("workflow_runs.id"))
    type: Mapped[str] = mapped_column(String)
    payload: Mapped[dict] = mapped_column(JSON)
    idempotency_key: Mapped[str] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String)

    run: Mapped[WorkflowRun] = relationship(back_populates="events")


class CostLedger(Base):
    __tablename__ = "cost_ledger"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("workflow_runs.id"))
    project_id: Mapped[str] = mapped_column(ForeignKey("video_projects.id"))
    shot_id: Mapped[str | None] = mapped_column(String, nullable=True)
    kind: Mapped[str] = mapped_column(String)  # image | video | tts | layout
    estimated: Mapped[float] = mapped_column(Float)
    actual: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String)

    run: Mapped[WorkflowRun] = relationship(back_populates="cost_entries")
    project: Mapped[VideoProject] = relationship(back_populates="cost_entries")


class ModelProtocol(Base):
    __tablename__ = "model_protocols"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String)
    mode: Mapped[str] = mapped_column(String)  # builtin | custom
    base_url: Mapped[str] = mapped_column(String)
    auth_scheme: Mapped[str] = mapped_column(String)
    request_mapping: Mapped[dict] = mapped_column(JSON)
    response_mapping: Mapped[dict] = mapped_column(JSON)
    capabilities: Mapped[dict] = mapped_column(JSON)
    pricing: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[str] = mapped_column(String)
    updated_at: Mapped[str] = mapped_column(String)


class UserCredential(Base):
    __tablename__ = "user_credentials"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    protocol_id: Mapped[str] = mapped_column(String)
    # 环境变量引用名（env:XXX）或 "encrypted:" 占位标记（表示走 encrypted_key）
    api_key_ref: Mapped[str] = mapped_column(String)
    encrypted_key: Mapped[str | None] = mapped_column(String, nullable=True)  # Fernet 密文（前端直填）
    model_id: Mapped[str] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String)


class SpecVersion(Base):
    __tablename__ = "spec_versions"
    __table_args__ = (UniqueConstraint("project_id", "version", name="uq_spec_project_version"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("video_projects.id"))
    version: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String)
    story_bible_json: Mapped[dict] = mapped_column(JSON)
    shot_list_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    panel_script_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String, default="DRAFT")
    approved_at: Mapped[str | None] = mapped_column(String, nullable=True)
    superseded_by_id: Mapped[str | None] = mapped_column(String, nullable=True)
    reject_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String)


class Keyframe(Base):
    __tablename__ = "keyframes"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    shot_id: Mapped[str] = mapped_column(String)
    version: Mapped[int] = mapped_column(Integer)
    prompt: Mapped[str] = mapped_column(Text)
    negative_prompt: Mapped[str | None] = mapped_column(String, nullable=True)  # 画风通用负面词
    ref_images: Mapped[list] = mapped_column(JSON)
    url: Mapped[str | None] = mapped_column(String, nullable=True)
    protocol_id: Mapped[str] = mapped_column(String)
    model_id: Mapped[str] = mapped_column(String)
    qc_result: Mapped[str] = mapped_column(String)
    approved_at: Mapped[str | None] = mapped_column(String, nullable=True)
    superseded_by_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String)


class KeyframeApproval(Base):
    """逐镜强制审批记录（ADR-3）：每个关键帧版本必须单独批准。"""

    __tablename__ = "keyframe_approvals"
    __table_args__ = (
        UniqueConstraint("keyframe_id", name="uq_approval_keyframe"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    keyframe_id: Mapped[str] = mapped_column(String)
    shot_id: Mapped[str] = mapped_column(String)
    decision: Mapped[str] = mapped_column(String)  # approved | rejected
    reason: Mapped[str | None] = mapped_column(String, nullable=True)
    decided_at: Mapped[str] = mapped_column(String)


class VideoClip(Base):
    __tablename__ = "video_clips"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    shot_id: Mapped[str] = mapped_column(String)
    keyframe_id: Mapped[str] = mapped_column(String)
    version: Mapped[int] = mapped_column(Integer)
    job_id: Mapped[str] = mapped_column(String)
    protocol_id: Mapped[str] = mapped_column(String)
    model_id: Mapped[str] = mapped_column(String)
    url: Mapped[str | None] = mapped_column(String, nullable=True)
    duration_sec: Mapped[float] = mapped_column(Float)
    qc_result: Mapped[str] = mapped_column(String)
    superseded_by_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String)


class MangaPage(Base):
    __tablename__ = "manga_pages"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(String)
    page_index: Mapped[int] = mapped_column(Integer)
    layout_spec: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String)


class MangaPanel(Base):
    __tablename__ = "manga_panels"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    page_id: Mapped[str] = mapped_column(String)
    order: Mapped[int] = mapped_column(Integer)
    shape: Mapped[str] = mapped_column(String)
    visual_prompt: Mapped[str] = mapped_column(Text)
    bubble_text: Mapped[list] = mapped_column(JSON)
    shot_size: Mapped[str | None] = mapped_column(String, nullable=True)
    hook: Mapped[str | None] = mapped_column(String, nullable=True)  # 卡点：钩子/反转/悬念
    negative_prompt: Mapped[str | None] = mapped_column(String, nullable=True)  # 画风通用负面词
    bubble_type: Mapped[str | None] = mapped_column(String, nullable=True)
    bubble_position: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # 气泡锚点 {x,y}
    layout_hint: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # 构图留白约束
    ref_images: Mapped[list] = mapped_column(JSON, default=list)  # 角色定妆照锚点（FR-10A.2）
    location_id: Mapped[str | None] = mapped_column(String, nullable=True)  # 场景锚点（FR-10A.2）
    control: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # ControlNet：{mode,imageUrl,strength}（P2）
    effects: Mapped[list] = mapped_column(JSON, default=list)  # 视觉特效贴纸（P2）
    image_url: Mapped[str | None] = mapped_column(String, nullable=True)
    regenerate_mode: Mapped[str | None] = mapped_column(String, nullable=True)  # full | inpaint
    degrade_reason: Mapped[str | None] = mapped_column(String, nullable=True)  # 降级原因（FR-13.3）
    approved_at: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String)


class RenderJob(Base):
    """渲染任务：短剧视频合成 / 动漫页面排版导出。"""

    __tablename__ = "render_jobs"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("video_projects.id"))
    kind: Mapped[str] = mapped_column(String)  # video | manga
    status: Mapped[str] = mapped_column(String)  # pending | running | done | failed
    output_url: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String)


class CharacterLook(Base):
    """FR-14 角色妆造：与身份特征分离的可变外观，换妆造不重建角色。

    版本化沿用「新建 + 旧记录标 superseded」；identity 在 Character.identity_profile（规格快照内），
    妆造变化不触碰身份特征。
    """

    __tablename__ = "character_looks"
    __table_args__ = (
        UniqueConstraint("character_id", "version", name="uq_character_look_version"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    character_id: Mapped[str] = mapped_column(String)
    version: Mapped[int] = mapped_column(Integer)
    outfit: Mapped[str] = mapped_column(Text)
    makeup: Mapped[str | None] = mapped_column(Text, nullable=True)
    hairstyle: Mapped[str | None] = mapped_column(Text, nullable=True)
    accessories: Mapped[list] = mapped_column(JSON, default=list)
    episode_range: Mapped[str | None] = mapped_column(String, nullable=True)
    reference_image_url: Mapped[str | None] = mapped_column(String, nullable=True)
    superseded_by_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String)


class CharacterAsset(Base):
    """角色视觉资产：身份板 / 三视图 / 表情表（跨格、跨集复用的锚点）。

    版本化沿用「新建 + 旧记录标 superseded」；不修改已提交的 SpecVersion 快照。
    """

    __tablename__ = "character_assets"
    __table_args__ = (
        UniqueConstraint("character_id", "kind", "version", name="uq_character_asset_version"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    character_id: Mapped[str] = mapped_column(String)
    series_id: Mapped[str | None] = mapped_column(String, nullable=True)
    kind: Mapped[str] = mapped_column(String)  # identity_board | three_view | expression_sheet
    version: Mapped[int] = mapped_column(Integer)
    prompt: Mapped[str] = mapped_column(Text)
    ref_images: Mapped[list] = mapped_column(JSON, default=list)
    image_url: Mapped[str | None] = mapped_column(String, nullable=True)
    protocol_id: Mapped[str] = mapped_column(String)
    model_id: Mapped[str] = mapped_column(String)
    superseded_by_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String)


class AdaptationPlan(Base):
    """局部视觉/妆造适配计划：按画格版本化落库，不改写规格快照。"""

    __tablename__ = "adaptation_plans"
    __table_args__ = (
        UniqueConstraint("panel_id", "version", name="uq_adaptation_panel_version"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    panel_id: Mapped[str] = mapped_column(String)
    spec_id: Mapped[str] = mapped_column(String)
    version: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String)  # identify | decided | applied | no_change
    plan_json: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String)


class DialogueTranslation(Base):
    """译文快照：按规格 + 语言存一份，不改写不可变规格（ADR-2 / FR-12.5 P2 可选）。

    对白/旁白译文落独立表，短剧合成与动漫排版按需取用；源规格保持不可变。
    """

    __tablename__ = "dialogue_translations"
    __table_args__ = (
        UniqueConstraint("spec_id", "language", name="uq_translation_spec_lang"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    spec_id: Mapped[str] = mapped_column(String)
    kind: Mapped[str] = mapped_column(String)  # drama | manga
    language: Mapped[str] = mapped_column(String)
    source_language: Mapped[str] = mapped_column(String, default="zh")
    shots: Mapped[dict] = mapped_column(JSON, default=dict)  # {shotId: 译文}
    panels: Mapped[dict] = mapped_column(JSON, default=dict)  # {panelId: [译文...]}
    created_at: Mapped[str] = mapped_column(String)


class GenerationJob(Base):
    """M0 mock 作业记录：submit 幂等键落库，poll 推进状态。"""

    __tablename__ = "generation_jobs"
    __table_args__ = (UniqueConstraint("job_key", name="uq_job_key"),)

    job_key: Mapped[str] = mapped_column(String, primary_key=True)
    kind: Mapped[str] = mapped_column(String)  # image | video | tts | layout
    status: Mapped[str] = mapped_column(String)  # pending | running | done | failed | cancelled
    result_url: Mapped[str | None] = mapped_column(String, nullable=True)
    error: Mapped[str | None] = mapped_column(String, nullable=True)
    estimated_cost: Mapped[float] = mapped_column(Float)
    actual_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    polls: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[str] = mapped_column(String)
    updated_at: Mapped[str] = mapped_column(String)


class ProviderJob(Base):
    """真实 provider 的异步作业映射：本地幂等键 → 外部 job/operation id。

    独立成表而非给 GenerationJob 加列，避免旧 dev.db 需要迁移；create_all 可直接补表。
    """

    __tablename__ = "provider_jobs"

    job_key: Mapped[str] = mapped_column(String, primary_key=True)
    provider_id: Mapped[str] = mapped_column(String)
    external_id: Mapped[str | None] = mapped_column(String, nullable=True)
    degrade_reason: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String)


# ---------- 系列 / 剧集 / 资产库（ADR-9 跨集一致性） ----------


class Series(Base):
    __tablename__ = "series"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    title: Mapped[str] = mapped_column(String)
    genre: Mapped[str] = mapped_column(String)
    style: Mapped[str] = mapped_column(String)  # 全系列统一画风
    status: Mapped[str] = mapped_column(String, default="drafting")
    created_at: Mapped[str] = mapped_column(String)
    updated_at: Mapped[str] = mapped_column(String)

    episodes: Mapped[list[Episode]] = relationship(back_populates="series")


class Episode(Base):
    __tablename__ = "episodes"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    series_id: Mapped[str] = mapped_column(ForeignKey("series.id"))
    index: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String)
    synopsis: Mapped[str] = mapped_column(Text)
    project_id: Mapped[str] = mapped_column(String)  # 关联 VideoProject
    status: Mapped[str] = mapped_column(String, default="outline")
    created_at: Mapped[str] = mapped_column(String)

    series: Mapped[Series] = relationship(back_populates="episodes")


class Prop(Base):
    __tablename__ = "props"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    series_id: Mapped[str] = mapped_column(ForeignKey("series.id"))
    kind: Mapped[str] = mapped_column(String)  # prop | costume | scene | vehicle | other
    name: Mapped[str] = mapped_column(String)
    description: Mapped[str] = mapped_column(Text)
    reference_image_url: Mapped[str | None] = mapped_column(String, nullable=True)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[str] = mapped_column(String)


class ProviderSelection(Base):
    """决策 #36：provider 选择持久化（重启后恢复）。"""

    __tablename__ = "provider_selections"
    __table_args__ = (
        UniqueConstraint("role", name="uq_provider_selection_role"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    role: Mapped[str] = mapped_column(String)  # llm | image | video
    provider_id: Mapped[str] = mapped_column(String)
    model: Mapped[str | None] = mapped_column(String, nullable=True)
    base_url: Mapped[str | None] = mapped_column(String, nullable=True)
    api_key_ref: Mapped[str | None] = mapped_column(String, nullable=True)
    updated_at: Mapped[str] = mapped_column(String)


class GenerationCache(Base):
    """FR-20 生成缓存：命中不扣费。cacheKey = hash(prompt+refImages+params+model)。"""

    __tablename__ = "generation_cache"
    __table_args__ = (
        UniqueConstraint("cache_key", name="uq_generation_cache_key"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    cache_key: Mapped[str] = mapped_column(String)
    asset_url: Mapped[str | None] = mapped_column(String, nullable=True)
    hit_count: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String)


# 避免未使用导入告警（Boolean / Text 等由列定义直接引用）
_ = (Boolean, Text)
